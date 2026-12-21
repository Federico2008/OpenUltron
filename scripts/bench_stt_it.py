# ruff: noqa: E501
"""Italian speech-to-text benchmark: WER, instant-command hit rate, pause-to-thinking latency.

Run on the Windows PC (needs internet for Edge TTS and the Whisper models):

    uv run python scripts/bench_stt_it.py [--out DIR]

It synthesises the clips with Edge TTS (Italian voices), converts them to 16 kHz mono,
keeps them in a temporary folder (or --out) and never plays or commits them. Each clip is
transcribed with the same settings the desktop orb uses (``ULTRON_LANGUAGE=it`` is forced).
Targets: mean WER <= 15%, >= 95% instant commands exact, median latency <= 2.0 s.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import os
import re
import statistics
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SR = 16000
VOICES = (
    "it-IT-DiegoNeural",
    "it-IT-IsabellaNeural",
    "it-IT-GiuseppeMultilingualNeural",
)
TARGET_WER = 0.15
TARGET_INSTANT_PCT = 95.0
TARGET_LATENCY_MS = 2000.0

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

from ultron import stt_fast  # noqa: E402


@dataclass(frozen=True)
class Clip:
    kind: str  # instant | brain | names | silence
    text: str  # expected text ("" for silence)
    voice: str


_INSTANT = [
    "alza il volume",
    "abbassa il volume",
    "volume al 40 per cento",
    "metti in pausa",
    "prossima canzone",
    "apri la calcolatrice",
    "scorri verso il basso",
    "scheda successiva",
    "luminosità 70",
]
_BRAIN = [
    "Ultron, che tempo fa a Milano domani?",
    "ricordami di chiamare la mamma alle sette",
    "cosa ho in calendario giovedì?",
    "apri YouTube e metti musica lo-fi",
    "manda una mail su Gmail a Marco",
    "modalità pilota, apri la calcolatrice e fai dodici più trenta",
]
_NAMES = [
    "scrivi a Federico Bianchi su WhatsApp",
    "chiama Giulia Ferrari e Luca Romano",
    "ricordami la riunione con Alessandro Conti",
]
_SILENCE = ["rumore bianco", "ronzio", "silenzio"]


def build_clips() -> list[Clip]:
    clips: list[Clip] = []
    for i, text in enumerate(_INSTANT):
        clips.append(Clip("instant", text, VOICES[i % 3]))
    for i, text in enumerate(_BRAIN):
        clips.append(Clip("brain", text, VOICES[i % 3]))
    for i, text in enumerate(_NAMES):
        clips.append(Clip("names", text, VOICES[i % 3]))
    for i, label in enumerate(_SILENCE):
        clips.append(Clip("silence", "", VOICES[i % 3]))
        del label
    return clips


# ---- metrics -------------------------------------------------------------------------


def normalize(text: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", text.lower()).split()


def wer(expected: str, got: str) -> float:
    ref, hyp = normalize(expected), normalize(got)
    if not ref:
        return 0.0 if not hyp else 1.0
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i]
        for j, h in enumerate(hyp, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h)))
        prev = cur
    return prev[-1] / len(ref)


@contextmanager
def _fake_tools() -> Iterator[list]:
    """Stub every side effect of the instant commands; record the (tool, args) calls."""
    from ultron.server import self_dev
    from ultron.server import ultron_brain as b

    calls: list = []
    saved = {
        n: getattr(b, n)
        for n in (
            "_run_tool",
            "_pilot",
            "_vision",
            "_forget_voice",
            "_voice_setup",
            "_restart",
        )
    }
    saved_sd = (self_dev.activity, self_dev.waiting)

    def run_tool(conv, name, args, said=""):
        calls.append((name, args))
        return f"tool:{name}"

    b._run_tool = run_tool
    for n in ("_pilot", "_vision"):
        setattr(b, n, lambda on, n=n: f"helper:{n}({on})")
    for n in ("_forget_voice", "_voice_setup", "_restart"):
        setattr(b, n, lambda n=n: f"helper:{n}()")
    self_dev.activity = lambda: "busy"
    self_dev.waiting = lambda: True
    try:
        yield calls
    finally:
        for n, f in saved.items():
            setattr(b, n, f)
        self_dev.activity, self_dev.waiting = saved_sd


def instant_route(said: str):
    """What the instant layer does with `said` (fake tools): (tool, args), reply text, or None."""
    from ultron.server import ultron_brain as b

    prev = os.environ.get("ULTRON_LANGUAGE")
    os.environ["ULTRON_LANGUAGE"] = "it"
    try:
        with _fake_tools() as calls:
            out = b._instant("bench", said)
            return calls[0] if calls else out
    finally:
        if prev is None:
            os.environ.pop("ULTRON_LANGUAGE", None)
        else:
            os.environ["ULTRON_LANGUAGE"] = prev


def silent_ok(text: str) -> bool:
    """Silence/noise must give empty text or a hallucination the orb filters out."""
    from ultron import ultron_desktop

    t = text.strip()
    return not t or bool(ultron_desktop._HALLUCINATION.match(t))


def to_16k_mono(data: np.ndarray, sr: int) -> np.ndarray:
    if data.ndim > 1:
        data = data.mean(axis=1)
    if (
        sr != SR
    ):  # linear interpolation: good enough for a benchmark, no extra dependency
        n = int(round(len(data) * SR / sr))
        data = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data)
    return np.ascontiguousarray(data, dtype=np.float32)


def measure_latency(
    transcribe: Callable[[np.ndarray], str],
    audio: np.ndarray,
    pause_s: float,
    sleep: Callable[[float], None] = time.sleep,
) -> float:
    """Ms from the end of the pause to the transcript, with the speculative run in flight."""
    spec = stt_fast.Speculative(transcribe)
    spec.on_pause(audio)
    sleep(max(0.0, pause_s - stt_fast.PAUSE_SPECULATE_S))
    t0 = time.perf_counter()
    spec.result(audio)
    return (time.perf_counter() - t0) * 1000


# ---- running -------------------------------------------------------------------------


@dataclass
class Row:
    clip: Clip
    got: str
    wer: float
    ms: float
    seconds: float
    ok: bool  # instant: same route as the exact text; silence: filtered; else wer-based


def run(
    clips: list[Clip],
    synth: Callable[[str, str], np.ndarray],
    transcribe: Callable[[np.ndarray], str],
    out: Path,
    pause_s: float = 1.1,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Row]:
    import soundfile as sf

    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, c in enumerate(clips):
        audio = synth(c.text, c.voice)
        sf.write(out / f"{i:02d}_{c.kind}.wav", audio, SR)
        t0 = time.perf_counter()
        got = transcribe(audio)
        ms = (time.perf_counter() - t0) * 1000
        secs = len(audio) / SR
        if 3.5 <= secs <= 4.5:  # the plan's latency window
            ms = measure_latency(transcribe, audio, pause_s, sleep)
        if c.kind == "silence":
            ok, w = silent_ok(got), 0.0
        else:
            w = wer(c.text, got)
            ok = w <= TARGET_WER
            if c.kind == "instant":
                want = instant_route(c.text)
                ok = want is not None and instant_route(got) == want
        rows.append(Row(c, got, w, ms, secs, ok))
    return rows


def summarize(rows: list[Row]) -> dict:
    spoken = [r for r in rows if r.clip.kind != "silence"]
    inst = [r for r in rows if r.clip.kind == "instant"]
    sil = [r for r in rows if r.clip.kind == "silence"]
    lat = [r.ms for r in spoken if 3.5 <= r.seconds <= 4.5]
    return {
        "wer_mean": statistics.mean(r.wer for r in spoken) if spoken else 0.0,
        "instant_pct": 100.0 * sum(r.ok for r in inst) / len(inst) if inst else 0.0,
        "latency_median_ms": statistics.median(lat) if lat else None,
        "latency_n": len(lat),
        "silence_ok": sum(r.ok for r in sil),
        "silence_total": len(sil),
    }


def format_table(rows: list[Row]) -> str:
    head = f"{'tipo':8} {'atteso':44} {'trascritto':44} {'WER':>6} {'ms':>7} {'ok':>3}"
    lines = [head, "-" * len(head)]
    for r in rows:
        lines.append(
            f"{r.clip.kind:8} {r.clip.text[:44]:44} {r.got.strip()[:44]:44} "
            f"{r.wer * 100:5.0f}% {r.ms:7.0f} {'si' if r.ok else 'NO':>3}"
        )
    return "\n".join(lines)


def format_summary(s: dict) -> str:
    lat = s["latency_median_ms"]
    lat_txt = (
        "n/d (nessuna clip di 3,5-4,5 s)"
        if lat is None
        else f"{lat:.0f} ms su {s['latency_n']} clip"
    )
    lat_ok = lat is not None and lat <= TARGET_LATENCY_MS
    return "\n".join(
        [
            f"WER medio: {s['wer_mean'] * 100:.1f}% (bersaglio <= {TARGET_WER * 100:.0f}%) "
            f"{'OK' if s['wer_mean'] <= TARGET_WER else 'NO'}",
            f"Comandi istantanei esatti: {s['instant_pct']:.0f}% (bersaglio >= {TARGET_INSTANT_PCT:.0f}%) "
            f"{'OK' if s['instant_pct'] >= TARGET_INSTANT_PCT else 'NO'}",
            f"Latenza mediana: {lat_txt} (bersaglio <= {TARGET_LATENCY_MS:.0f} ms) "
            f"{'OK' if lat_ok else 'NO'}",
            f"Silenzi/rumore filtrati: {s['silence_ok']}/{s['silence_total']}",
            "Se la velocita' non basta: proporre base per frasi brevi + small per lunghe (non applicare).",
        ]
    )


# ---- real backends (Windows PC) ------------------------------------------------------


def _edge_synth(text: str, voice: str) -> np.ndarray:
    import edge_tts
    import soundfile as sf

    if not text:  # silence/noise clip: 2 s of faint noise, no TTS
        rng = np.random.default_rng(0)
        return (rng.standard_normal(SR * 2) * 0.002).astype(np.float32)

    async def grab() -> bytes:
        buf = b""
        async for ch in edge_tts.Communicate(text, voice).stream():
            if ch["type"] == "audio":
                buf += ch["data"]
        return buf

    data, sr = sf.read(io.BytesIO(asyncio.run(grab())), dtype="float32")
    return to_16k_mono(data, sr)


def load_real() -> tuple[
    Callable[[str, str], np.ndarray], Callable[[np.ndarray], str], float
]:
    import edge_tts  # noqa: F401  (fail early, with a clear message)
    from faster_whisper import WhisperModel

    from ultron import ultron_desktop

    os.environ["ULTRON_LANGUAGE"] = "it"
    cfg, threads = stt_fast.stt_config(), stt_fast.cpu_threads()
    stt = WhisperModel(
        cfg.stt_model, device="cpu", compute_type="int8", cpu_threads=threads
    )
    stt_fast.warm(stt)
    pause_s = float(ultron_desktop._DEFAULTS["pause_s"])
    return (
        _edge_synth,
        lambda a: ultron_desktop.Ears._transcribe(stt, a),
        pause_s,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--out", type=Path, help="folder for the generated clips (default: temp)"
    )
    args = ap.parse_args(argv)
    try:
        synth, transcribe, pause_s = load_real()
    except ImportError as e:
        print(
            f"Dipendenza mancante: {e}. Esegui lo script sul PC con Ultron installato.",
            file=sys.stderr,
        )
        return 2
    out = args.out or Path(tempfile.mkdtemp(prefix="ultron_bench_"))
    rows = run(build_clips(), synth, transcribe, out, pause_s=pause_s)
    print(format_table(rows))
    print()
    print(format_summary(summarize(rows)))
    print(f"\nClip in: {out} (non committarle)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
