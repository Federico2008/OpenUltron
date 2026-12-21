"""Tests for the telemetry SQLite store."""

from __future__ import annotations

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ultron.core.events import EventBus, EventType
from ultron.core.types import TelemetryRecord
from ultron.telemetry.store import TelemetryStore

# Schema written by releases that still shipped Pearl mining (commit 3fd7ad9):
# the telemetry table carries mining_session_id and a mining_stats table exists.
_LEGACY_TELEMETRY_DDL = """\
CREATE TABLE IF NOT EXISTS telemetry (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp       REAL    NOT NULL,
    model_id        TEXT    NOT NULL,
    engine          TEXT    NOT NULL DEFAULT '',
    agent           TEXT    NOT NULL DEFAULT '',
    prompt_tokens   INTEGER NOT NULL DEFAULT 0,
    prompt_tokens_evaluated INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens    INTEGER NOT NULL DEFAULT 0,
    latency_seconds REAL    NOT NULL DEFAULT 0.0,
    ttft            REAL    NOT NULL DEFAULT 0.0,
    cost_usd        REAL    NOT NULL DEFAULT 0.0,
    energy_joules   REAL    NOT NULL DEFAULT 0.0,
    power_watts     REAL    NOT NULL DEFAULT 0.0,
    gpu_utilization_pct  REAL NOT NULL DEFAULT 0.0,
    gpu_memory_used_gb   REAL NOT NULL DEFAULT 0.0,
    gpu_temperature_c    REAL NOT NULL DEFAULT 0.0,
    throughput_tok_per_sec REAL NOT NULL DEFAULT 0.0,
    prefill_latency_seconds REAL NOT NULL DEFAULT 0.0,
    decode_latency_seconds  REAL NOT NULL DEFAULT 0.0,
    energy_method   TEXT    NOT NULL DEFAULT '',
    energy_vendor   TEXT    NOT NULL DEFAULT '',
    batch_id        TEXT    NOT NULL DEFAULT '',
    is_warmup       INTEGER NOT NULL DEFAULT 0,
    cpu_energy_joules    REAL NOT NULL DEFAULT 0.0,
    gpu_energy_joules    REAL NOT NULL DEFAULT 0.0,
    dram_energy_joules   REAL NOT NULL DEFAULT 0.0,
    ane_energy_joules    REAL NOT NULL DEFAULT 0.0,
    soc_energy_joules    REAL NOT NULL DEFAULT 0.0,
    energy_basis    TEXT    NOT NULL DEFAULT '',
    tokens_per_joule     REAL NOT NULL DEFAULT 0.0,
    energy_per_output_token_joules REAL NOT NULL DEFAULT 0.0,
    throughput_per_watt  REAL NOT NULL DEFAULT 0.0,
    prefill_energy_joules REAL NOT NULL DEFAULT 0.0,
    decode_energy_joules REAL NOT NULL DEFAULT 0.0,
    mean_itl_ms          REAL NOT NULL DEFAULT 0.0,
    median_itl_ms        REAL NOT NULL DEFAULT 0.0,
    p90_itl_ms           REAL NOT NULL DEFAULT 0.0,
    p95_itl_ms           REAL NOT NULL DEFAULT 0.0,
    p99_itl_ms           REAL NOT NULL DEFAULT 0.0,
    std_itl_ms           REAL NOT NULL DEFAULT 0.0,
    is_streaming         INTEGER NOT NULL DEFAULT 0,
    token_counting_version INTEGER,
    mining_session_id    TEXT,
    metadata        TEXT    NOT NULL DEFAULT '{}'
);
"""

_LEGACY_MINING_STATS_DDL = """\
CREATE TABLE IF NOT EXISTS mining_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at REAL NOT NULL,
    provider_id TEXT NOT NULL,
    shares_submitted INTEGER NOT NULL DEFAULT 0,
    shares_accepted INTEGER NOT NULL DEFAULT 0,
    blocks_found INTEGER NOT NULL DEFAULT 0,
    hashrate REAL NOT NULL DEFAULT 0,
    uptime_seconds REAL NOT NULL DEFAULT 0,
    last_share_at REAL,
    last_error TEXT,
    payout_target TEXT NOT NULL DEFAULT 'solo',
    fees_owed INTEGER NOT NULL DEFAULT 0
);
"""


class TestTelemetryStore:
    def test_creates_table(self, tmp_path: Path) -> None:
        store = TelemetryStore(tmp_path / "test.db")
        rows = store._fetchall()
        assert rows == []
        store.close()

    def test_uses_wal_with_normal_synchronous(self, tmp_path: Path) -> None:
        store = TelemetryStore(tmp_path / "test.db")
        journal_mode = store._conn.execute("PRAGMA journal_mode").fetchone()[0]
        synchronous = store._conn.execute("PRAGMA synchronous").fetchone()[0]
        busy_timeout = store._conn.execute("PRAGMA busy_timeout").fetchone()[0]

        assert journal_mode.lower() == "wal"
        assert synchronous == 1
        assert busy_timeout == 5000
        store.close()

    def test_concurrent_record_writes_are_serialized(self, tmp_path: Path) -> None:
        store = TelemetryStore(tmp_path / "test.db")

        def write_one(i: int) -> None:
            store.record(
                TelemetryRecord(
                    timestamp=time.time(),
                    model_id=f"model-{i}",
                    engine="test",
                )
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(write_one, range(32)))

        assert len(store._fetchall()) == 32
        store.close()

    def test_record_values(self, tmp_path: Path) -> None:
        store = TelemetryStore(tmp_path / "test.db")
        rec = TelemetryRecord(
            timestamp=time.time(),
            model_id="qwen3:8b",
            engine="ollama",
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
            latency_seconds=0.5,
            cost_usd=0.001,
        )
        store.record(rec)
        rows = store._fetchall()
        assert len(rows) == 1
        assert rows[0][2] == "qwen3:8b"  # model_id column
        store.close()

    def test_bus_subscription(self, tmp_path: Path) -> None:
        store = TelemetryStore(tmp_path / "test.db")
        bus = EventBus()
        store.subscribe_to_bus(bus)

        rec = TelemetryRecord(
            timestamp=time.time(),
            model_id="test-model",
            engine="vllm",
        )
        bus.publish(EventType.TELEMETRY_RECORD, {"record": rec})

        rows = store._fetchall()
        assert len(rows) == 1
        assert rows[0][2] == "test-model"
        store.close()

    def test_bus_subscription_is_idempotent(self, tmp_path: Path) -> None:
        store = TelemetryStore(tmp_path / "test.db")
        bus = EventBus()
        store.subscribe_to_bus(bus)
        store.subscribe_to_bus(bus)

        rec = TelemetryRecord(timestamp=time.time(), model_id="once", engine="test")
        bus.publish(EventType.TELEMETRY_RECORD, {"record": rec})

        assert len(store._fetchall()) == 1
        store.close()

    def test_resubscribe_moves_store_to_new_bus(self, tmp_path: Path) -> None:
        store = TelemetryStore(tmp_path / "test.db")
        old_bus = EventBus()
        new_bus = EventBus()
        store.subscribe_to_bus(old_bus)
        store.subscribe_to_bus(new_bus)

        rec = TelemetryRecord(timestamp=time.time(), model_id="new", engine="test")
        old_bus.publish(EventType.TELEMETRY_RECORD, {"record": rec})
        new_bus.publish(EventType.TELEMETRY_RECORD, {"record": rec})

        assert len(store._fetchall()) == 1
        store.close()

    def test_close_unsubscribes_from_bus_and_is_idempotent(
        self, tmp_path: Path
    ) -> None:
        store = TelemetryStore(tmp_path / "test.db")
        bus = EventBus()
        store.subscribe_to_bus(bus)

        store.close()
        store.close()
        bus.publish(
            EventType.TELEMETRY_RECORD,
            {
                "record": TelemetryRecord(
                    timestamp=time.time(), model_id="late", engine="test"
                )
            },
        )

        assert store._event_bus is None
        assert bus._subscribers[EventType.TELEMETRY_RECORD] == []

    def test_closed_store_rejects_new_subscription(self, tmp_path: Path) -> None:
        store = TelemetryStore(tmp_path / "test.db")
        store.close()

        try:
            store.subscribe_to_bus(EventBus())
        except RuntimeError as exc:
            assert str(exc) == "TelemetryStore is closed"
        else:  # pragma: no cover - regression assertion
            raise AssertionError("closed store accepted a new subscription")

    def test_close_and_reopen(self, tmp_path: Path) -> None:
        db_path = tmp_path / "test.db"
        store = TelemetryStore(db_path)
        rec = TelemetryRecord(timestamp=time.time(), model_id="m1", engine="e1")
        store.record(rec)
        store.close()

        store2 = TelemetryStore(db_path)
        rows = store2._fetchall()
        assert len(rows) == 1
        store2.close()

    def test_metadata_json_roundtrip(self, tmp_path: Path) -> None:
        store = TelemetryStore(tmp_path / "test.db")
        rec = TelemetryRecord(
            timestamp=time.time(),
            model_id="m1",
            engine="e1",
            metadata={"key": "value", "nested": [1, 2, 3]},
        )
        store.record(rec)
        import json

        rows = store._fetchall()
        meta = json.loads(rows[0][-1])  # metadata is last column
        assert meta["key"] == "value"
        assert meta["nested"] == [1, 2, 3]
        store.close()

    def test_opens_db_created_with_mining_tables(self, tmp_path: Path) -> None:
        import json

        db = tmp_path / "telemetry.db"
        con = sqlite3.connect(db)
        con.executescript(_LEGACY_TELEMETRY_DDL + _LEGACY_MINING_STATS_DDL)
        con.execute(
            "INSERT INTO telemetry (timestamp, model_id, mining_session_id, metadata)"
            " VALUES (?, ?, ?, ?)",
            (1.0, "old-model", "abc", '{"legacy": true}'),
        )
        con.commit()
        con.close()

        store = TelemetryStore(db)
        store.record(
            TelemetryRecord(
                timestamp=time.time(),
                model_id="test-model",
                engine="test-engine",
                prompt_tokens=10,
                completion_tokens=5,
                latency_seconds=0.1,
                metadata={"key": "value"},
            )
        )
        rows = store.list_recent(limit=10)
        assert len(rows) == 2
        new_row, old_row = rows  # ordered by timestamp DESC
        assert new_row["model_id"] == "test-model"
        assert json.loads(new_row["metadata"]) == {"key": "value"}
        assert old_row["model_id"] == "old-model"
        assert old_row["mining_session_id"] == "abc"
        store.close()


class TestTelemetryRecordFields:
    def test_tokens_per_joule_field_exists(self):
        rec = TelemetryRecord(timestamp=1.0, model_id="test")
        assert hasattr(rec, "tokens_per_joule")
        assert rec.tokens_per_joule == 0.0

    def test_tokens_per_joule_set(self):
        rec = TelemetryRecord(timestamp=1.0, model_id="test", tokens_per_joule=80.0)
        assert rec.tokens_per_joule == 80.0

    def test_batching_delays_commit(self, tmp_path: Path) -> None:
        db_path = tmp_path / "test.db"
        # flush_interval_seconds=0 disables the background flusher so the
        # buffered/flushed states below are deterministic, not a race.
        store = TelemetryStore(db_path, batch_size=2, flush_interval_seconds=0)
        rec = TelemetryRecord(timestamp=time.time(), model_id="m1", engine="e1")

        store.record(rec)
        # Should not be in DB yet because batch_size is 2 and we haven't flushed
        # Need a separate connection to check because store._fetchall() calls flush()!
        assert _count_rows_via_own_connection(db_path) == 0

        # Hit batch size
        store.record(rec)
        assert _count_rows_via_own_connection(db_path) == 2
        store.close()

    def test_background_flush_makes_records_visible(self, tmp_path: Path) -> None:
        # A partial batch must become visible to OTHER connections within the
        # flush interval even if no further write ever arrives — the background
        # flusher covers the "traffic stopped mid-batch" case that per-record
        # stale checks cannot.
        db_path = tmp_path / "test.db"
        store = TelemetryStore(db_path, batch_size=50, flush_interval_seconds=0.05)
        rec = TelemetryRecord(timestamp=time.time(), model_id="m1", engine="e1")
        store.record(rec)

        deadline = time.time() + 5.0
        rows = 0
        while time.time() < deadline:
            rows = _count_rows_via_own_connection(db_path)
            if rows:
                break
            time.sleep(0.02)
        assert rows == 1
        store.close()

    def test_close_flushes_and_is_idempotent(self, tmp_path: Path) -> None:
        db_path = tmp_path / "test.db"
        store = TelemetryStore(db_path, batch_size=50, flush_interval_seconds=0)
        rec = TelemetryRecord(timestamp=time.time(), model_id="m1", engine="e1")
        store.record(rec)
        store.close()
        assert _count_rows_via_own_connection(db_path) == 1
        store.close()  # second close must be a no-op, not a ProgrammingError


def _count_rows_via_own_connection(db_path: Path) -> int:
    """Count telemetry rows through a separate connection (like the aggregator)."""
    import contextlib
    import sqlite3

    # NB: sqlite3's ``with conn`` is a TRANSACTION context (it does not close);
    # ``contextlib.closing`` actually closes the connection.
    with contextlib.closing(sqlite3.connect(db_path)) as conn:
        return len(conn.execute("SELECT * FROM telemetry").fetchall())
