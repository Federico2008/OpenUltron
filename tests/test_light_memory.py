"""Ultron must not hold memory for things it isn't using (RAM work)."""

from __future__ import annotations

import subprocess
import sys
import threading
import types

import numpy as np
import pytest

from ultron import light_whisper, ultron_voice


def _python(code: str) -> str:
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


# -- PyTorch stays out ---------------------------------------------------------------


@pytest.fixture
def fake_modules(monkeypatch, tmp_path):
    """tmp_path is importable; both libraries are forgotten before and after."""
    names = ("torch", "faster_whisper")
    before = {n: sys.modules.pop(n) for n in names if n in sys.modules}
    monkeypatch.syspath_prepend(str(tmp_path))
    yield tmp_path
    for n in names:
        sys.modules.pop(n, None)
    sys.modules.update(before)


def test_torch_is_hidden_only_while_importing_and_only_here(fake_modules):
    tmp_path = fake_modules
    (tmp_path / "torch.py").write_text("loaded = True\n")
    (tmp_path / "faster_whisper.py").write_text(
        "try:\n    import torch\n    saw = True\nexcept ImportError:\n    saw = False\n"
        "import threading\nother = []\n"
        "def _t():\n    import torch\n    other.append(torch.loaded)\n"
        "t = threading.Thread(target=_t); t.start(); t.join()\n"
    )
    finders = list(sys.meta_path)

    fw = light_whisper.load()

    assert fw.saw is False  # hidden from the library...
    assert fw.other == [True]  # ...but not from another thread (Kokoro loading)
    assert sys.meta_path == finders
    assert light_whisper.load() is fw


def test_finder_is_removed_when_the_import_fails(fake_modules):
    (fake_modules / "faster_whisper.py").write_text("raise ImportError('broken')\n")
    finders = list(sys.meta_path)
    with pytest.raises(ImportError, match="broken"):
        light_whisper.load()
    assert sys.meta_path == finders


def test_speech_backend_and_agents_do_not_load_their_libraries():
    out = _python(
        "import sys, ultron.speech.faster_whisper, ultron.agents.hybrid\n"
        "from ultron.tools.storage import ensure_backends; ensure_backends()\n"
        "print([m for m in ('ctranslate2', 'faster_whisper', 'torch', 'openai')"
        " if m in sys.modules])"
    )
    assert out == "[]"


def test_hybrid_agent_still_installs_the_openai_retry(monkeypatch):
    from ultron.agents.hybrid import _base

    calls = []
    monkeypatch.setattr(_base, "patch_openai_globally", lambda: calls.append(1))

    class Agent(_base.LocalCloudAgent):
        agent_id = "t"

        def _run_paradigm(self, *a, **k):
            return "", {}

    Agent.__abstractmethods__ = frozenset()
    Agent(types.SimpleNamespace(), "m")
    assert calls == [1]


def test_available_does_not_load_a_model(monkeypatch):
    from ultron.speech import faster_whisper as mod

    def boom(*a, **k):
        raise RuntimeError("no such device")

    monkeypatch.setattr(mod, "WhisperModel", boom)
    backend = mod.FasterWhisperBackend()
    assert backend.available() is True  # nothing was loaded to answer
    assert backend.health() is False
    assert backend.available() is False  # a real failure is remembered
    monkeypatch.setattr(mod, "WhisperModel", None)
    assert mod.FasterWhisperBackend().available() is False


# -- the voice effect without scipy --------------------------------------------------


def test_lowpass_matches_scipy():
    # scipy.signal: b, a = butter(2, 260 / 12000); lfilter(b, a, [1, 0, 0, 0, 0, 0])
    want = [0.00110473, 0.00431265, 0.00831184, 0.01190728, 0.01512013, 0.0179713]
    got = ultron_voice._lowpass(np.array([1.0, 0, 0, 0, 0, 0]), 260, 24000)
    assert np.allclose(got, want, atol=1e-8)


@pytest.mark.parametrize("n", [0, 1, 6, 7, 8, 50])
def test_comb_matches_its_definition(n):
    x = np.random.default_rng(1).normal(size=n).astype(np.float32)
    want = x.astype(np.float64)
    for i in range(7, n):
        want[i] += 0.5 * want[i - 7]
    assert np.allclose(ultron_voice._comb(x, 7, 0.5), want)


def test_voice_effect_needs_no_scipy():
    out = _python(
        "import sys, numpy as np\nfrom ultron import ultron_voice as v\n"
        "t = np.sin(np.arange(24000) / 17).astype(np.float32) / 2\n"
        "y = v.fx(t, 24000, 1.0)\n"
        "print(y.shape == t.shape, float(abs(y).max()) <= 0.91, 'scipy' in sys.modules)"
    )
    assert out == "True True False"


# -- processes that only wait --------------------------------------------------------


def test_watchdog_imports_nothing_heavy():
    out = _python(
        "import sys, ultron.desktop_watchdog\n"
        "print([m for m in ('numpy', 'httpx', 'ultron.ultron_desktop')"
        " if m in sys.modules])"
    )
    assert out == "[]"


def test_watchdog_restarts_after_a_crash_and_stops_on_quit(monkeypatch):
    from ultron import desktop_watchdog as wd

    codes, cmds = [3, 0], []

    def call(cmd):
        cmds.append(cmd)
        return codes.pop(0)

    monkeypatch.setattr(wd.subprocess, "call", call)
    monkeypatch.setattr(wd.time, "sleep", lambda s: None)
    monkeypatch.setattr(wd.sys, "argv", ["x", "--open"])
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "1")
    wd.watchdog()
    assert len(cmds) == 2
    assert cmds[0][1:] == ["-m", "ultron.ultron_desktop", "--child", "--open"]


def test_browser_helper_stops_only_when_the_browser_is_closed(monkeypatch):
    from ultron.server import browser_control as bc

    monkeypatch.setattr(threading.Thread, "start", lambda self: None)
    worker, stopped = bc._Worker(), []
    worker._pw = types.SimpleNamespace(stop=lambda: stopped.append(1))
    worker._ctx = types.SimpleNamespace(cookies=lambda url: [])
    worker._release_if_closed()
    assert not stopped and hasattr(worker, "_pw")

    def closed(url):
        raise RuntimeError("Target closed")

    worker._ctx = types.SimpleNamespace(cookies=closed)
    worker._release_if_closed()
    assert stopped == [1] and not hasattr(worker, "_pw") and worker._ctx is None
