# ruff: noqa: E501
import re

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
    assert "WhatsApp" in c.hints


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


# -- final review fixes ---------------------------------------------------------------


def test_desktop_system_prompt_italian_has_no_sir(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    from ultron import lang

    for text in (ultron_desktop.Brain.system_prompt(), lang.t("brain_down")):
        words = re.findall(r"\w+", text.lower())
        assert "sir" not in words and "signore" not in words
        assert "Federico" not in text


def test_desktop_system_prompt_english(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert ultron_desktop.Brain.system_prompt() == (
        "You are Ultron, the user's personal AI assistant, created by your creator. "
        "Your manner is calm, confident, precise and a little dramatic, but always loyal and helpful to the user. "
        "You are speaking out loud: answer in one to three short sentences, no lists or markdown."
    )
    from ultron import lang

    assert lang.t("brain_down") == "Sorry, I can't reach my brain right now."


def test_brain_down_italian_is_filled_locally(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    said = []

    class Mouth:
        gen = 0

        def say(self, t):
            said.append(t)

    import httpx

    def boom(*a, **k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(ultron_desktop._http, "stream", boom)  # an open Ultron answers
    b = ultron_desktop.Brain(Mouth())
    b.ask("ciao")
    assert said == ["Scusa Federico, non riesco a raggiungere il mio cervello."]
    # the history that goes back to the cloud never carries the real name
    assert all("Federico" not in m["content"] for m in b.history)


def _fake_whisper(monkeypatch):
    import sys
    import types

    made = []

    class WM:
        encode = None

        def __init__(self, name, **kw):
            made.append((name, kw))
            self.hf_tokenizer = types.SimpleNamespace(get_vocab_size=lambda: 1)

    mod = types.ModuleType("faster_whisper")
    mod.WhisperModel = WM
    monkeypatch.setitem(sys.modules, "faster_whisper", mod)
    return made


def test_english_models_as_before_no_warmup(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    monkeypatch.delenv("ULTRON_DESKTOP_STT", raising=False)
    made = _fake_whisper(monkeypatch)
    warmed = []
    monkeypatch.setattr(stt_fast, "warm", lambda m: warmed.append(m))
    ultron_desktop.Ears(app=None)._models()
    assert [name for name, _ in made] == ["tiny.en", "base.en"]
    assert [kw["cpu_threads"] for _, kw in made] == [2, 0]
    assert warmed == []


def test_italian_models_use_threads_and_warm(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.delenv("ULTRON_DESKTOP_STT", raising=False)
    made = _fake_whisper(monkeypatch)
    warmed = []
    monkeypatch.setattr(stt_fast, "warm", lambda m: warmed.append(m))
    ultron_desktop.Ears(app=None)._models()
    assert made[0][0] == "tiny" and made[1][0] == "small"
    assert made[0][1]["cpu_threads"] == stt_fast.cpu_threads()
    assert len(warmed) == 2


def test_subtitles_hallucination_is_narrow():
    assert ultron_desktop._HALLUCINATION.match("Sottotitoli e revisione a cura di QTSS")
    assert not ultron_desktop._HALLUCINATION.match("sottotitoli in italiano")
    assert not ultron_desktop._HALLUCINATION.match("metti i sottotitoli in italiano")


def test_notify_text_is_filled_locally(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    assert ultron_desktop._persona("Buongiorno NOMEUTENTE.") == "Buongiorno Federico."
