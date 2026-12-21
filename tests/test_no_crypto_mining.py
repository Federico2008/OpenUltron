"""Test di guardia: il mining di criptovalute (Pearl) non deve tornare nella repo."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SPEC = "docs/superpowers/specs/2026-12-21-italiano-avvio-whatsapp-mining-design.md"
MSG = f"Un aggiornamento ha reintrodotto codice di mining: vedi {SPEC}"

FORBIDDEN = re.compile(
    r"\bpearl\b|pearld|prl1[qp]|MinerRegistry|MiningProvider|\bultron\.mining\b"
    r"|mining_sidecar|mining_stats|mining_session_id|record_mining_stats|mining-pearl",
    re.I,
)


def test_mining_package_is_gone():
    assert importlib.util.find_spec("ultron.mining") is None, MSG


def test_cli_has_no_mining_commands():
    from ultron.cli import cli

    assert "mine" not in cli.commands and "pearl" not in cli.commands, MSG


def test_pyproject_has_no_mining_extras():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert not FORBIDDEN.search(text), MSG


def test_source_has_no_mining_references():
    hits = [
        f"{p}:{n}"
        for p in (ROOT / "src").rglob("*.py")
        for n, line in enumerate(
            p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1
        )
        if FORBIDDEN.search(line)
    ]
    assert hits == [], MSG + "\n" + "\n".join(hits[:30])


def test_guard_ignores_research_mining_and_training_miner():
    assert not FORBIDDEN.search(
        "from ultron.evals.datasets.research_mining import ResearchMiningDataset"
    )
    assert not FORBIDDEN.search(
        "miner = TrainingDataMiner(trace_store, min_quality=0.5)"
    )
