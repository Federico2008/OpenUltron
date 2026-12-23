"""From a sound in the room to a question, and from the answer to a sound."""

from __future__ import annotations

import queue
import sys
import threading
import time
import types

import numpy as np
import pytest

ultron_desktop = pytest.importorskip("ultron.ultron_desktop")

from ultron import stt_fast, ultron_voice, voice_id  # noqa: E402

QUIET = np.full(1280, 20, np.int16)
TALK = np.full(1280, 4000, np.int16)
HUM = np.full(1280, 3000, np.int16)  # as loud as a voice, but it isn't one


class Mic:
    """Plays chunks, then raises like a microphone that was unplugged."""

    def __init__(self, *parts):
        self.chunks = [c for part, n in parts for c in [part] * n]

    def read(self):
        time.sleep(0.002)  # the models work while the sound comes in
        if not self.chunks:
            raise EOFError
        return self.chunks.pop(0)


class Model:
    """A Whisper that hears *text* and remembers how long each clip was."""

    def __init__(self, text, sure=-0.3):
        self.text, self.sure, self.heard, self.loads = text, sure, [], 0

    def preload(self):
        self.loads += 1

    def transcribe(self, audio, **kwargs):
        self.heard.append(len(audio) / 16000)
        seg = types.SimpleNamespace(text=self.text, avg_logprob=self.sure)
        return iter([seg]), None


class Mouth:
    def __init__(self, speaking=False):
        self.speaking, self.last_spoke = speaking, 0.0
        self.said, self.lines, self.stops = [], [], 0

    def say(self, text):
        self.lines.append(text)

    def stop(self):
        self.stops += 1
        self.speaking = False

    def echo(self, heard):
        return False


@pytest.fixture
def listen(monkeypatch):
    """Runs the listening loop on some sound: (questions asked, app, tiny, small)."""
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setattr(voice_id, "is_owner", lambda audio: True)
    monkeypatch.setattr(
        stt_fast, "is_speech", lambda audio: abs(audio[-1] * 32768 - 4000) < 1
    )

    def run(*parts, wake="Ultron.", text="Ultron, che ore sono?", **how):
        asked = queue.Queue()
        app = types.SimpleNamespace(
            s=dict(ultron_desktop._DEFAULTS),
            mouth=Mouth(how.pop("speaking", False)),
            hud_listening=False,
            conversing=how.pop("conversing", False),
            states=[],
            brain=types.SimpleNamespace(busy=False, ask=asked.put),
        )
        app.set_state = app.states.append
        for key, value in how.items():
            setattr(app.mouth, key, value)
        tiny = wake if isinstance(wake, Model) else Model(wake)
        small = Model(text)
        ears = ultron_desktop.Ears(app)
        with pytest.raises(EOFError):
            ears._loop(Mic(*parts), tiny, small)
        end = time.time() + 1
        while app.brain.busy and asked.empty() and time.time() < end:
            time.sleep(0.01)
        return list(asked.queue), app, tiny, small

    return run


def test_a_question_in_one_breath(listen):
    asked, app, tiny, small = listen((QUIET, 10), (TALK, 20), (QUIET, 30))
    assert asked == ["che ore sono?"]
    assert app.states[-1] == "thinking" or "thinking" in app.states
    # Recognised while still talking: the big model was loading before the end.
    assert tiny.heard[0] < 1.6 and small.loads == 1
    # The first look has the 0.4 s before the loud part: "Ul-tron" starts softly.
    assert small.heard[0] > (20 + 5) * 0.08


def test_talk_that_is_not_for_ultron(listen):
    asked, app, tiny, small = listen(
        (QUIET, 10), (TALK, 60), (QUIET, 30), wake="Ieri sera siamo andati al cinema"
    )
    assert asked == [] and small.heard == [] and app.mouth.stops == 0


def test_a_wake_word_the_model_is_not_sure_of_does_not_count(listen):
    asked, _, _, small = listen(
        (QUIET, 10), (TALK, 20), (QUIET, 30), wake=Model("Ultron!", sure=-1.5)
    )
    assert asked == [] and small.heard == []


def test_a_loud_game_never_wakes_the_models(listen):
    asked, _, tiny, _ = listen((QUIET, 10), (HUM, 200))
    assert asked == [] and tiny.heard == [] and tiny.loads == 0


def test_only_the_name_gets_an_answer(listen, monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    asked, app, _, _ = listen(
        (QUIET, 10), (TALK, 8), (QUIET, 40), text="Ultron.", wake="Ultron."
    )
    assert asked == [] and app.conversing
    assert app.mouth.lines == ["Sì, Federico?"]


def test_talking_over_ultron(listen):
    loud = np.full(1280, 4000, np.int16)
    asked, app, _, _ = listen(
        (QUIET, 10),
        (loud, 20),
        (QUIET, 30),
        speaking=True,
        said=[(time.time(), "Il tempo oggi è bello in tutta la regione")],
        wake="aspetta apri piuttosto la posta",
        text="Aspetta, apri piuttosto la posta.",
    )
    assert app.mouth.stops >= 1
    assert asked == ["Aspetta, apri piuttosto la posta."]


def test_one_stop_word_over_its_voice_is_enough(listen):
    asked, app, _, small = listen(
        (QUIET, 10),
        (TALK, 6),
        (QUIET, 20),
        speaking=True,
        conversing=True,
        said=[(time.time(), "Il tempo oggi è bello")],
        wake="Basta!",
    )
    assert app.mouth.stops == 1 and not app.conversing
    assert asked == [] and small.heard == []


def test_its_own_voice_does_not_stop_it(listen):
    _, app, _, _ = listen(
        (QUIET, 10),
        (TALK, 12),
        (QUIET, 20),
        speaking=True,
        said=[(time.time(), "Il tempo oggi è bello, basta un ombrello piccolo")],
        wake="basta un ombrello",
    )
    assert app.mouth.stops == 0


def test_a_follow_up_needs_no_name(listen):
    asked, _, tiny, _ = listen(
        (QUIET, 10),
        (TALK, 15),
        (QUIET, 30),
        conversing=True,
        last_spoke=time.time() - 1,
        text="E domani?",
    )
    assert asked == ["E domani?"] and tiny.heard == []


@pytest.mark.parametrize(
    ("said", "seconds"),
    [
        (None, 1.1),  # still working on it
        ("", 1.1),
        ("che ore sono?", 0.6),
        ("apri Chrome.", 0.6),
        ("alza il volume", 0.6),
        ("manda un messaggio a", 1.1),
        ("apri Chrome e", 1.1),
        ("metti un promemoria,", 1.1),
        ("Grazie a tutti", 1.1),  # what Whisper writes for silence
        ("basta", 0),
    ],
)
def test_how_long_the_silence_must_be(said, seconds):
    assert ultron_desktop._patience(said, 1.1) == seconds


def test_a_shorter_pause_chosen_by_the_user_wins():
    assert ultron_desktop._patience("che ore sono?", 0.4) == 0.4


@pytest.mark.parametrize(
    "heard",
    ["Ultron", "ustron che ore sono", "Oltron,", "Uitron", "l'otron", "Uspron le mie"],
)
def test_spellings_of_the_name(heard):
    assert ultron_desktop._WAKE_ANY.search(heard)


@pytest.mark.parametrize(
    "heard",
    ["oltre", "il patrone", "l'altro treno", "un neutrone", "elettronica", "padrone"],
)
def test_other_words_are_not_the_name(heard):
    assert not ultron_desktop._WAKE_ANY.search(heard)


def test_a_dead_microphone_is_noticed(monkeypatch):
    class Stream:
        def __init__(self, callback, **kw):
            self.callback = callback

        def start(self):
            self.callback(np.ones((1280, 1), np.int16), 1280, None, None)

        def close(self):
            pass

    monkeypatch.setitem(
        sys.modules, "sounddevice", types.SimpleNamespace(InputStream=Stream)
    )
    with ultron_desktop.Mic(None) as mic:
        assert mic.read().shape == (1280,)
        real = mic.chunks.get
        monkeypatch.setattr(
            mic, "chunks", types.SimpleNamespace(get=lambda timeout: real(timeout=0.01))
        )
        with pytest.raises(RuntimeError, match="microphone"):
            mic.read()


# -- the answer -----------------------------------------------------------------------


def test_the_first_words_do_not_wait_for_the_full_stop():
    cut = ultron_desktop.next_sentence
    long = "Domani a Milano ci sarà il sole, con una massima di 21"
    assert cut(long, True) == (
        "Domani a Milano ci sarà il sole,",
        "con una massima di 21",
    )
    assert cut(long, False) == ("", long)
    assert cut("Sì, certo che", True) == ("", "Sì, certo che")  # too short to be alone
    assert cut("Fatto. Altro?", True) == ("Fatto.", "Altro?")


class Card:
    """A sound card that notes what it plays."""

    played: list = []
    opened = 0

    def __init__(self, **kw):
        Card.opened += 1

    def start(self):
        pass

    def write(self, x):
        Card.played.append(len(x))

    abort = close = start


@pytest.fixture
def mouth(monkeypatch):
    monkeypatch.setitem(
        sys.modules, "sounddevice", types.SimpleNamespace(OutputStream=Card)
    )
    monkeypatch.setitem(
        sys.modules, "comtypes", types.SimpleNamespace(CoInitialize=lambda: None)
    )
    monkeypatch.setattr(ultron_voice, "warm", lambda *lines: None)
    Card.played, Card.opened = [], 0
    return ultron_desktop.Mouth(dict(ultron_desktop._DEFAULTS))


def _until(what):
    end = time.time() + 3
    while not what() and time.time() < end:
        time.sleep(0.005)
    assert what()


def test_it_speaks_while_the_rest_is_still_coming(mouth, monkeypatch):
    go_on = threading.Event()

    def edge(text):
        yield np.zeros(2400, np.float32), 24000
        go_on.wait(3)
        yield np.zeros(4800, np.float32), 24000

    monkeypatch.setattr(mouth, "_edge", edge)
    mouth.say("Ciao Federico.")
    _until(lambda: sum(Card.played) == 2400)
    assert mouth.speaking  # the sentence isn't over
    go_on.set()
    _until(lambda: not mouth.speaking)
    assert sum(Card.played) == 7200 and Card.opened == 1
    assert [text for _, text in mouth.said] == ["Ciao Federico."]


def test_stop_cuts_a_sentence_short(mouth, monkeypatch):
    monkeypatch.setattr(
        Card, "write", lambda s, x: (Card.played.append(len(x)), time.sleep(0.01))
    )
    monkeypatch.setattr(
        mouth, "_edge", lambda text: iter([(np.zeros(240000, np.float32), 24000)])
    )
    mouth.say("Una frase molto lunga.")
    _until(lambda: Card.played)
    mouth.stop()
    _until(lambda: not mouth.speaking)
    assert sum(Card.played) < 48000


def test_without_internet_the_offline_voice_takes_over_at_once(mouth, monkeypatch):
    tried, spoken = [], []

    def edge(text):
        tried.append(text)
        raise OSError("no internet")
        yield

    monkeypatch.setattr(mouth, "_edge", edge)
    monkeypatch.setattr(mouth, "_local", lambda text, gen: spoken.append(text))
    mouth.say("Prima frase.")
    mouth.say("Seconda frase.")
    _until(lambda: len(spoken) == 2)
    assert spoken == ["Prima frase.", "Seconda frase."]
    assert tried == ["Prima frase."]  # the second doesn't wait for another failure
