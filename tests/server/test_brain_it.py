# ruff: noqa: E501
"""Italian spoken language in the brain: yes/no, guard prompt, name privacy, templates."""

from __future__ import annotations

import ast
import json
import pathlib

import pytest

pytest.importorskip("fastapi")

from ultron import lang, ultron_voice, voice_id  # noqa: E402
from ultron.server import assistant_tools, ultron_brain  # noqa: E402

SERVER = pathlib.Path(ultron_brain.__file__).parent

# One English sentence per "confirm" template found in the server tools, with sample
# values filled in. test_confirm_samples_cover_every_template keeps this list honest.
CONFIRM_SAMPLES = [
    # desktop_control.py (4)
    "I'm about to click “Delete” in Notepad. That may delete, send, buy, install or change something. Say yes to click it, or cancel.",
    "I'm about to press alt+f4 in the active window. That can close or delete things. Say yes to press it, or cancel.",
    "I'm about to press enter in Slack. With the text box “Message” there, that may send, post or submit what's typed. Say yes to press it, or cancel.",
    "I'm about to click “Send” in Outlook. That may delete, send, buy, install or change something. Say yes to click it, or cancel.",
    # pc_control.py (4)
    "I'd like to open example.com. Say yes to open it, or cancel.",
    "I'm about to close chrome.exe (3 processes). Unsaved work there may be lost. Say yes to close it, or cancel.",
    "I can delete 120 temp files older than a day, freeing about 85 MB. Say yes to clean them, or cancel.",
    "I'm about to disable Spotify starting with Windows. Say yes to confirm, or cancel.",
    # browser_control.py (2)
    "I'd like to open example.com in the Ultron browser. Say yes to open it, or cancel.",
    "I'm about to click “Buy now” in the Ultron browser. That may buy, send, submit or change something. Say yes to click it, or cancel.",
    # assistant_tools.py (3)
    "I'm about to move report.pdf to Documents. Say yes to move it, or cancel.",
    "setup.exe is a program or script; opening it runs it. Say yes to run it, or cancel.",
    "I'm about to shut down the PC. Unsaved work may be lost. Say yes to shut down, or cancel.",
    # bugbounty.py (1)
    "A deep scan of app.example.com sends many active requests (sensitive-path probes and nuclei). It's in scope. Say yes to run it, or cancel.",
]


def _confirm_entries() -> int:
    n = 0
    for path in SERVER.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Dict):
                n += sum(
                    isinstance(k, ast.Constant)
                    and k.value == "confirm"
                    and isinstance(v, (ast.JoinedStr, ast.Constant, ast.BinOp))
                    for k, v in zip(node.keys, node.values, strict=True)
                )
    return n


def test_confirm_samples_cover_every_template():
    assert _confirm_entries() == len(CONFIRM_SAMPLES)


@pytest.fixture
def it(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.delenv("ULTRON_VOICE", raising=False)


@pytest.mark.parametrize("en", CONFIRM_SAMPLES)
def test_confirm_templates_are_localized(it, en):
    out = lang.localize(en)
    assert out != en
    assert "Say yes" not in out and "cancel." not in out
    assert "Dimmi sì" in out and "annulla" in out


def test_confirm_keeps_variable_parts(it):
    out = lang.localize(CONFIRM_SAMPLES[5])
    assert "chrome.exe" in out and "3 processi" in out
    out = lang.localize(CONFIRM_SAMPLES[2])
    assert "enter" in out and "Slack" in out and "“Message”" in out
    assert "nuclei" in lang.localize(CONFIRM_SAMPLES[-1])
    no_nuclei = CONFIRM_SAMPLES[-1].replace(" and nuclei", "")
    assert lang.localize(no_nuclei) != no_nuclei


def test_confirm_untouched_in_english(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert lang.localize(CONFIRM_SAMPLES[0]) == CONFIRM_SAMPLES[0]


@pytest.mark.parametrize(
    "s",
    [
        "sì", "si", "Sì sì", "certo", "vai", "conferma", "confermo", "fallo",
        "procedi", "va bene", "ok", "sì, chiudilo", "sì per favore", "Sì, Ultron.",
        "yes", "ok",
    ],
)  # fmt: skip
def test_italian_yes(s):
    assert ultron_brain._YES.match(s) or ultron_brain._restates(
        s, "Chiudo Calcolatrice?"
    )


@pytest.mark.parametrize(
    "s",
    [
        "no", "no grazie", "annulla", "lascia stare", "lascia perdere", "fermati",
        "non farlo", "cancel",
    ],
)  # fmt: skip
def test_italian_no(s):
    assert ultron_brain._NO.match(s)


@pytest.mark.parametrize("s", ["va bene", "sì", "certo", "procedi", "fallo"])
def test_yes_is_never_no(s):
    assert not ultron_brain._NO.match(s)


@pytest.mark.parametrize(
    "s", ["no", "non farlo", "annulla", "lascia perdere", "no grazie"]
)
def test_no_is_never_yes(s):
    assert not ultron_brain._YES.match(s)


def test_yes_with_extra_words_is_not_plain_yes():
    assert not ultron_brain._YES.match("sì ma cambia l'oggetto")


def test_si_and_rest():
    m = ultron_brain._YES_AND.match("sì, e poi apri Chrome")
    assert m and m.group(m.lastindex).strip().startswith("e poi apri Chrome")


def test_restates_italian(it):
    asked = lang.localize(CONFIRM_SAMPLES[5])
    assert ultron_brain._restates("sì, chiudi chrome.exe", asked)
    assert not ultron_brain._restates("sì ma non chiuderlo", asked)


def test_guard_prompt_italian(it):
    p = ultron_brain._guard_prompt()
    assert (
        "Rispondi sempre in italiano, con frasi brevi adatte a essere lette ad alta "
        "voce. Tono formale ma cordiale. Quando ti rivolgi all'utente usa la parola "
        "NOMEUTENTE al posto del suo nome: verrà sostituita sul suo PC. Non usare "
        "mai 'signore'."
    ) in p


def test_guard_prompt_english_unchanged(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert "Rispondi" not in ultron_brain._guard_prompt()


def capture_cloud_requests(monkeypatch, reply_text):
    """Replace the brain's streamed HTTP call; record every JSON body sent."""
    sent: list[dict] = []

    def fake_stream(self_or_method, url=None, **kw):
        raise AssertionError("unused")

    class FakeResp:
        def raise_for_status(self):
            pass

        def iter_lines(self):
            chunk = {"choices": [{"delta": {"content": reply_text}}]}
            yield "data: " + json.dumps(chunk)
            yield "data: [DONE]"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def stream(method, url, json=None, **kw):
        sent.append(json)
        return FakeResp()

    monkeypatch.setattr(ultron_brain.httpx, "stream", stream)
    monkeypatch.setattr(
        ultron_brain.httpx,
        "post",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no post")),
    )
    return sent


def test_name_never_in_cloud_messages(it, monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    monkeypatch.setattr(ultron_brain, "_instant", lambda *a, **k: None)
    monkeypatch.setattr(ultron_brain, "_prefetch", lambda *a, **k: None)
    monkeypatch.setattr(
        assistant_tools,
        "memory_facts",
        lambda: ["Il compleanno di Federico è a maggio"],
    )
    ultron_brain._DRAFTS.clear()
    ultron_brain._FINAL.clear()
    sent = capture_cloud_requests(monkeypatch, reply_text="Certo, NOMEUTENTE.")
    history = [
        {"role": "user", "content": "ciao"},
        {"role": "assistant", "content": "Sì, Federico?"},
        {"role": "user", "content": "chiamami Federico, ok?"},
    ]
    text, _ = ultron_brain.reply("t", history)
    assert sent
    blob = json.dumps(sent)
    assert "Federico" not in blob, blob[blob.index("Federico") - 200 :][:400]
    assert "NOMEUTENTE" in json.dumps(sent)
    assert text == "Certo, NOMEUTENTE."
    assert lang.fill_name(text) == "Certo, Federico."


def test_time_in_prompt_is_italian(it, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    monkeypatch.setattr(ultron_brain, "_instant", lambda *a, **k: None)
    monkeypatch.setattr(ultron_brain, "_prefetch", lambda *a, **k: None)
    monkeypatch.setattr(assistant_tools, "memory_facts", lambda: [])
    sent = capture_cloud_requests(monkeypatch, reply_text="Ok.")
    ultron_brain.reply("t2", [{"role": "user", "content": "ciao"}])
    sys_text = sent[0]["messages"][0]["content"]
    assert "Current local time:" in sys_text
    assert any(d in sys_text for d in lang._DAYS)


def test_approved_texts_italian(it, monkeypatch):
    draft = {"kind": "pc", "action": "x", "args": {}, "say": "x"}
    assert ultron_brain._approved("c", draft, "annulla") == "Va bene, annullato."
    mail = {"to": "a@b.it", "subject": "s", "body": "b"}
    assert ultron_brain._approved("c", mail, "no grazie") == lang.t("draft_discarded")
    monkeypatch.setattr(ultron_brain, "_modules", lambda: ())
    assert ultron_brain._approved("c", draft, "sì") == lang.t("action_disabled")


def test_announce_draft_italian(it):
    d = {
        "kind": "pc",
        "say": "I'd like to open example.com. Say yes to open it, or cancel.",
    }
    assert "Vorrei aprire example.com" in ultron_brain._announce(d)


def test_default_voice(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.delenv("ULTRON_VOICE", raising=False)
    assert ultron_voice.default_voice() == "it-IT-DiegoNeural"
    monkeypatch.setenv("ULTRON_VOICE", "it-IT-IsabellaNeural")
    assert ultron_voice.default_voice() == "it-IT-IsabellaNeural"
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    monkeypatch.delenv("ULTRON_VOICE")
    assert ultron_voice.default_voice() == "en-US-ChristopherNeural"


def test_voice_lines(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert voice_id.lines() == [
        "Ultron, che tempo fa oggi in città?",
        "Ultron, apri la posta e leggimi l'ultimo messaggio.",
        "Ultron, imposta un timer di dieci minuti e ricordami di fare stretching.",
    ]
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert voice_id.lines() == voice_id.LINES
