import pytest

from ultron import stt_fast, ultron_desktop


def test_config_it(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.delenv("ULTRON_DESKTOP_STT", raising=False)
    c = stt_fast.stt_config()
    assert (c.wake_model, c.stt_model, c.language) == ("tiny", "small", "it")
    assert "promemoria" in c.hints


def test_config_it_override(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setenv("ULTRON_DESKTOP_STT", "base")
    assert stt_fast.stt_config().stt_model == "base"


def test_config_en_unchanged(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    monkeypatch.delenv("ULTRON_DESKTOP_STT", raising=False)
    c = stt_fast.stt_config()
    assert (c.wake_model, c.stt_model, c.language) == ("tiny.en", "base.en", "en")
    assert "bug bounty" in c.hints


def test_beam(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert stt_fast.beam_for(1.8) == 1 and stt_fast.beam_for(4.0) == 3
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert stt_fast.beam_for(1.8) == 5 and stt_fast.beam_for(4.0) == 5


def test_cpu_threads():
    assert stt_fast.cpu_threads() >= 1


def test_warm_runs_silence_and_swallows_errors():
    seen = []

    class Fake:
        def transcribe(self, audio, **kw):
            seen.append((audio.dtype.name, len(audio)))
            return iter([]), None

    stt_fast.warm(Fake())
    assert seen == [("float32", 16000)]

    class Broken:
        def transcribe(self, audio, **kw):
            raise RuntimeError("boom")

    stt_fast.warm(Broken())  # must not raise


@pytest.mark.parametrize(
    "heard,rest",
    [
        ("Ehi Ultron, che ore sono?", "che ore sono?"),
        ("Ok Ultròn apri Chrome", "apri Chrome"),
        ("Ciao Altron, alza il volume", "alza il volume"),
    ],
)
def test_italian_wake_prefix(heard, rest):
    assert ultron_desktop._WAKE_PREFIX.sub("", heard).strip() == rest


@pytest.mark.parametrize(
    "junk",
    [
        "Sottotitoli creati dalla comunità Amara.org",
        "Grazie per la visione.",
        "Sottotitoli a cura di QTSS",
    ],
)
def test_italian_hallucinations(junk):
    assert ultron_desktop._HALLUCINATION.match(junk)


@pytest.mark.parametrize("w", ["basta", "fermati", "zitto", "silenzio", "stop"])
def test_italian_stop(w):
    assert ultron_desktop._STOP.match(w)
    assert not ultron_desktop._STOP.match("basta con la musica rock domani")


def test_persona_fills_name(monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    assert ultron_desktop._persona("Certo, NOMEUTENTE.") == "Certo, Federico."
    monkeypatch.setenv("ULTRON_CREATOR", "")
    assert "NOMEUTENTE" not in ultron_desktop._persona("Certo, NOMEUTENTE.")
