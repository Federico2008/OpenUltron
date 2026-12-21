# ruff: noqa: E501
"""Offline tests for scripts/bench_stt_it.py: fakes only, no network, no audio, no Whisper."""

import importlib.util
import pathlib
import sys

import numpy as np
import pytest

pytest.importorskip("fastapi")

PATH = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "bench_stt_it.py"
spec = importlib.util.spec_from_file_location("bench_stt_it", PATH)
bench = importlib.util.module_from_spec(spec)
sys.modules["bench_stt_it"] = bench
spec.loader.exec_module(bench)


def test_normalize_and_wer():
    assert bench.normalize("Ciao, Mondo!  Ultron.") == ["ciao", "mondo", "ultron"]
    assert bench.wer("alza il volume", "Alza il volume.") == 0.0
    assert bench.wer("alza il volume", "alza volume") == pytest.approx(1 / 3)
    assert bench.wer("a b", "") == 1.0
    assert bench.wer("", "") == 0.0
    assert bench.wer("a b c d", "x y z w q") == pytest.approx(5 / 4)


def test_clip_set_meets_plan():
    clips = bench.build_clips()
    kinds = [c.kind for c in clips]
    assert len(clips) >= 20
    assert kinds.count("instant") >= 8
    assert kinds.count("brain") >= 6
    assert kinds.count("names") >= 3
    assert kinds.count("silence") >= 3
    assert {c.voice for c in clips} >= set(bench.VOICES)
    assert any("YouTube" in c.text for c in clips)
    assert any("Gmail" in c.text for c in clips)


def test_every_instant_clip_routes_when_spoken_exactly():
    for c in bench.build_clips():
        if c.kind == "instant":
            assert bench.instant_route(c.text) is not None, c.text


def test_instant_route_differs_for_wrong_text():
    assert bench.instant_route("alza il volume") != bench.instant_route(
        "abbassa il volume"
    )
    assert bench.instant_route("che tempo fa a Milano domani") is None


def test_is_silent_ok():
    assert bench.silent_ok("")
    assert bench.silent_ok("Sottotitoli creati dalla comunità Amara.org")
    assert not bench.silent_ok("accendi la luce")


def test_to_16k_mono():
    stereo = np.ones((24000, 2), np.float32)
    out = bench.to_16k_mono(stereo, 24000)
    assert out.ndim == 1 and abs(len(out) - 16000) <= 2 and out.dtype == np.float32


def test_measure_latency_waits_pause_minus_speculate(monkeypatch):
    slept = []
    audio = np.zeros(16000 * 4, np.float32)
    ms = bench.measure_latency(lambda a: "ciao", audio, pause_s=1.1, sleep=slept.append)
    assert slept == [pytest.approx(1.1 - bench.stt_fast.PAUSE_SPECULATE_S)]
    assert ms >= 0


def test_run_with_fakes_and_summary(monkeypatch, tmp_path):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    clips = bench.build_clips()
    current = [""]

    def synth(text, voice):
        current[0] = text
        if text == "":  # silence clips: quiet noise
            return np.full(16000 * 2, 0.001, np.float32)
        return np.full(16000 * 4, 0.1, np.float32)  # 4 s: inside the latency window

    rows = bench.run(
        clips,
        synth=synth,
        transcribe=lambda a: current[0] if a.max() > 0.05 else "",
        out=tmp_path,
        sleep=lambda s: None,
    )
    assert len(rows) == len(clips)
    summary = bench.summarize(rows)
    assert summary["wer_mean"] == 0.0
    assert summary["instant_pct"] == 100.0
    assert summary["latency_median_ms"] is not None
    assert summary["silence_ok"] == summary["silence_total"]
    assert list(tmp_path.glob("*.wav"))
    table = bench.format_table(rows)
    assert "atteso" in table.splitlines()[0].lower()


def test_main_without_deps_reports_clearly(monkeypatch, capsys):
    monkeypatch.setattr(
        bench, "load_real", lambda: (_ for _ in ()).throw(ImportError("edge_tts"))
    )
    assert bench.main([]) == 2
    assert "edge_tts" in capsys.readouterr().err
