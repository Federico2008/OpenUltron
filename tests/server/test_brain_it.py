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
    # assistant_tools.py, calendar (1)
    "I'm about to delete the calendar event “Dentista” (domani alle 10:00). Say yes to delete it, or cancel.",
    # bugbounty.py (1)
    "A deep scan of app.example.com sends many active requests (sensitive-path probes and nuclei). It's in scope. Say yes to run it, or cancel.",
]


def _confirm_entries() -> list[list[str]]:
    """For every "confirm" template in the server tools: its literal text chunks."""
    found = []
    for path in SERVER.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Dict):
                for k, v in zip(node.keys, node.values, strict=True):
                    if isinstance(k, ast.Constant) and k.value == "confirm":
                        specs = {
                            id(c)
                            for f in ast.walk(v)
                            if isinstance(f, ast.FormattedValue)
                            for c in ast.walk(f)  # expressions and format specs
                        }
                        found.append(
                            [
                                c.value.strip()
                                for c in ast.walk(v)
                                if isinstance(c, ast.Constant)
                                and isinstance(c.value, str)
                                and c.value.strip()
                                and id(c) not in specs
                            ]
                        )
    return found


def test_confirm_samples_cover_every_template():
    entries = _confirm_entries()
    assert len(entries) == len(CONFIRM_SAMPLES)
    # Each template's literal parts are in some sample, and each sample has a template:
    # a reworded template (or a stale sample) fails here.
    used = set()
    for chunks in entries:
        hits = [
            i for i, smp in enumerate(CONFIRM_SAMPLES) if all(c in smp for c in chunks)
        ]
        assert hits, chunks
        used.update(hits)
    assert used == set(range(len(CONFIRM_SAMPLES)))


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
        "procedi", "va bene", "ok", "sì per favore", "Sì, Ultron.", "yes",
    ],
)  # fmt: skip
def test_italian_yes(s):
    assert ultron_brain._YES.match(s)


CLOSE_Q = (
    "Sto per chiudere chrome.exe (3 processi). Dimmi sì per confermare, oppure annulla."
)
POWER_Q = "Sto per spegnere il PC. Dimmi sì per spegnerlo, oppure annulla."


@pytest.mark.parametrize("s", ["sì, chiudilo", "si, chiudilo", "sì, chiudi chrome.exe"])
def test_italian_restated_yes(it, s):
    assert ultron_brain._restates(s, CLOSE_Q)


@pytest.mark.parametrize(
    "s",
    [
        "si chiude?", "si spegne?", "si sposta?", "sì?", "sì, però", "Sì, però.",
        "va bene, però", "sì anzi no", "sì, chiudilo?", "sì ma non chiuderlo",
    ],
)  # fmt: skip
def test_italian_not_approved(it, s):
    assert not ultron_brain._restates(s, CLOSE_Q)
    assert not ultron_brain._restates(s, POWER_Q)
    assert not ultron_brain._YES.match(s)


@pytest.mark.parametrize(
    "s",
    [
        "no", "no grazie", "annulla", "lascia stare", "lascia perdere", "fermati",
        "cancel",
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
    msgs = sent[0]["messages"]
    assert any(
        m["role"] == "user" and "chiamami NOMEUTENTE" in m["content"] for m in msgs
    )
    assert any(
        m["role"] == "assistant" and m["content"] == "Sì, NOMEUTENTE?" for m in msgs
    )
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


def test_mask_name_word_boundaries(it, monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Ed")
    assert lang.mask_name("Credo che Edoardo e Ed") == "Credo che Edoardo e NOMEUTENTE"
    monkeypatch.setenv("ULTRON_CREATOR", "Federico Rossi")
    assert lang.mask_name("Ciao federico, signor Rossi, Federico Rossi") == (
        "Ciao federico, signor NOMEUTENTE, NOMEUTENTE"
    )


def test_mask_only_in_italian(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    assert lang.mask_name("Federico") == "Federico"


def test_tool_result_masked_in_cloud(it, monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    ultron_brain._DRAFTS.clear()
    ultron_brain._FINAL.clear()
    sent = capture_cloud_requests(monkeypatch, reply_text="Fatto.")
    monkeypatch.setattr(ultron_brain, "_instant", lambda *a, **k: None)
    monkeypatch.setattr(ultron_brain, "_prefetch", lambda *a, **k: None)
    monkeypatch.setattr(assistant_tools, "memory_facts", lambda: [])
    monkeypatch.setattr(
        ultron_brain, "_recent_steps", lambda *a, **k: " Aperto per Federico Rossi."
    )
    ultron_brain.reply("tm", [{"role": "user", "content": "ciao"}])
    blob = json.dumps(sent)
    assert "Federico" not in blob and "NOMEUTENTE" in blob


def test_chat_stream_masks_everything(it, monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    sent = capture_cloud_requests(monkeypatch, reply_text="Ok")
    msgs = [
        {"role": "system", "content": "recent: aperto da Federico"},
        {"role": "tool", "content": "risultato per Federico"},
        {"role": "user", "content": [{"type": "text", "text": "ciao Federico"}]},
    ]
    for _ in ultron_brain._chat_stream(msgs):
        pass
    assert "Federico" not in json.dumps(sent) and "NOMEUTENTE" in json.dumps(sent)


def test_pilot_stream_masks(it, monkeypatch):
    from ultron.server import pilot_mode

    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    sent = []
    monkeypatch.setattr(
        pilot_mode,
        "_post",
        lambda httpx, url, body, headers: sent.append(body) or iter(()),
    )
    list(pilot_mode._stream([{"role": "user", "content": "scrivi a Federico"}]))
    assert sent and "Federico" not in json.dumps(sent)


def test_placeholder_filled_in_outgoing_email(it, monkeypatch):
    import smtplib

    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    got = {}

    class FakeSMTP:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def login(self, *a):
            pass

        def send_message(self, msg):
            got["subject"], got["body"] = msg["Subject"], msg.get_content()

    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(ultron_brain, "_creds", lambda: ("a@b.it", "pw"))
    ultron_brain.send_email("x@y.it", "Per NOMEUTENTE", "Grazie, NOMEUTENTE")
    assert got["subject"] == "Per Federico"
    assert got["body"].strip() == "Grazie, Federico"


def test_run_tool_fills_text_args(it, monkeypatch):
    from types import SimpleNamespace

    from ultron import owner_lock

    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    seen = {}
    mod = SimpleNamespace(
        NAMES={"type_text"}, run=lambda n, a, said: seen.update(a) or "ok", TOOLS=[]
    )
    monkeypatch.setattr(owner_lock, "allowed", lambda name: True)
    monkeypatch.setattr(ultron_brain, "_modules", lambda: (mod,))
    ultron_brain._run_tool_raw(
        "c", "type_text", {"text": "Ciao NOMEUTENTE", "app": "NOMEUTENTE"}
    )
    assert seen == {"text": "Ciao Federico", "app": "NOMEUTENTE"}


def test_desktop_canned_turn_has_no_sir(it):
    assert "sir" not in lang.t("who_am_i").lower()
    assert "signore" not in lang.t("who_am_i").lower()


def test_mask_name_particles_and_capitals(it, monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Marco Della Valle")
    assert lang.mask_name("Il colore della casa") == "Il colore della casa"
    assert lang.mask_name("Ciao Marco") == "Ciao NOMEUTENTE"
    assert lang.mask_name("Ciao Marco Della Valle") == "Ciao NOMEUTENTE"
    monkeypatch.setenv("ULTRON_CREATOR", "Rosa Bianchi")
    assert lang.mask_name("la rosa è rossa") == "la rosa è rossa"
    assert lang.mask_name("Rosa ha chiamato") == "NOMEUTENTE ha chiamato"


def test_query_arg_never_gets_name(it, monkeypatch):
    from types import SimpleNamespace

    from ultron import owner_lock

    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    seen = {}
    mod = SimpleNamespace(
        NAMES={"web_search"}, run=lambda n, a, said: seen.update(a) or "ok", TOOLS=[]
    )
    monkeypatch.setattr(owner_lock, "allowed", lambda name: True)
    monkeypatch.setattr(ultron_brain, "_modules", lambda: (mod,))
    ultron_brain._run_tool_raw("c", "web_search", {"query": "meteo, NOMEUTENTE"})
    assert seen == {"query": "meteo"}
    assert "Federico" not in str(seen) and "NOMEUTENTE" not in str(seen)


# -- final review: natural Italian yeses --------------------------------------------

NATURAL_YES = [
    "sì, vai", "sì, certo", "sì, fallo", "vai pure", "procedi pure",
    "d'accordo", "d’accordo", "sì, procedi", "Sì, vai pure!", "certo, certo",
]  # fmt: skip


@pytest.mark.parametrize("s", NATURAL_YES)
def test_natural_italian_yes(it, s):
    assert ultron_brain._YES.match(s), s


def test_certo_chiudilo_pure_restates(it):
    assert ultron_brain._restates("certo, chiudilo pure", CLOSE_Q)
    assert ultron_brain._restates("sì, certo, chiudilo", CLOSE_Q)
    assert ultron_brain._restates("sì, certo", CLOSE_Q)  # yes words are not "extra"
    assert not ultron_brain._restates("sì, per", CLOSE_Q)


@pytest.mark.parametrize(
    "s",
    [
        "sì, però...", "sì ma cambia l'oggetto", "anzi", "no", "sì, vai?",
        "vai pure?", "d'accordo?", "sì, anzi no", "procedi pure, ma non adesso",
    ],
)  # fmt: skip
def test_natural_yes_still_rejects(it, s):
    assert not ultron_brain._YES.match(s), s
    assert not ultron_brain._restates(s, CLOSE_Q), s


def test_pc_draft_approved_by_natural_yes(it, monkeypatch):
    from types import SimpleNamespace

    ran = []
    mod = SimpleNamespace(
        __name__="m", execute=lambda a, args: ran.append(a) or "Done."
    )
    monkeypatch.setattr(ultron_brain, "_modules", lambda: (mod,))
    monkeypatch.setattr(ultron_brain, "log_action", lambda *a, **k: None)
    for said in ("sì, vai", "vai pure", "certo, chiudilo pure", "d’accordo"):
        draft = {
            "kind": "pc",
            "mod": "m",
            "action": "close",
            "args": {},
            "say": CLOSE_Q,
        }
        assert ultron_brain._approved("c", draft, said) == "Fatto.", said
    assert len(ran) == 4


@pytest.mark.parametrize(
    "said", ["invia", "sì, invia", "inviala", "mandala", "mandalo", "sì, mandala"]
)
def test_email_draft_approved_by_natural_yes(it, monkeypatch, said):
    sent = []
    monkeypatch.setattr(
        ultron_brain, "send_email", lambda to, subject, body: sent.append(to)
    )
    monkeypatch.setattr(ultron_brain, "log_action", lambda *a, **k: None)
    mail = {"to": "a@b.it", "subject": "s", "body": "b"}
    assert "inviata" in ultron_brain._approved("c", mail, said)
    assert sent == ["a@b.it"]


@pytest.mark.parametrize("said", ["sì, però cambia l'oggetto", "anzi", "invia?"])
def test_email_draft_not_approved(it, monkeypatch, said):
    monkeypatch.setattr(
        ultron_brain,
        "send_email",
        lambda *a: (_ for _ in ()).throw(AssertionError("must not send")),
    )
    mail = {"to": "a@b.it", "subject": "s", "body": "b"}
    assert ultron_brain._approved("c", mail, said) is None


# -- final review: the real name never reaches a search, vision or self-dev -----------


def test_prefetch_search_never_gets_name(it, monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    seen = []
    monkeypatch.setattr(
        ultron_brain, "web_search", lambda q: seen.append(q) or [{"title": "x"}]
    )
    monkeypatch.setattr(ultron_brain, "log_action", lambda *a, **k: None)
    monkeypatch.setattr(ultron_brain, "_modules", lambda: ())
    out = ultron_brain._prefetch("c", "dimmi le news su Federico e la sua squadra")
    assert out is not None and seen, "the news question should be searched"
    assert "Federico" not in seen[0] and "federico" not in seen[0].lower()
    assert "NOMEUTENTE" not in seen[0]


def test_search_query_masks_name_even_without_prefetch(it, monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    assert ultron_brain._fill_arg("query", "news su Federico") == "news su"
    assert ultron_brain._fill_arg("query", "news su NOMEUTENTE") == "news su"


def test_vision_look_gets_masked_question(it, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ultron.server import vision_mode

    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    asked = []
    monkeypatch.setattr(
        vision_mode, "look", lambda image, q: asked.append(q) or "una scrivania"
    )
    monkeypatch.setattr(
        ultron_brain, "reply_events", lambda conv, messages: iter(["Ok."])
    )
    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    r = TestClient(app, base_url="http://127.0.0.1").post(
        "/v1/ultron/reply/stream",
        json={
            "messages": [{"role": "user", "content": "Federico, cosa vedi qui?"}],
            "image": "data:image/jpeg;base64,/9j/AAAA",
        },
    )
    assert r.status_code == 200
    assert asked and "Federico" not in asked[0] and "NOMEUTENTE" in asked[0]


def test_self_dev_request_is_masked(it, monkeypatch):
    from types import SimpleNamespace

    from ultron import owner_lock

    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    monkeypatch.setenv("ULTRON_SELF_DEV", "1")
    seen = {}
    mod = SimpleNamespace(
        NAMES={"self_dev"},
        run=lambda n, a, said: seen.update(a=a, said=said) or "ok",
        TOOLS=[],
    )
    monkeypatch.setattr(owner_lock, "allowed", lambda name: True)
    monkeypatch.setattr(ultron_brain, "_modules", lambda: (mod,))
    ultron_brain._run_tool_raw(
        "c",
        "self_dev",
        {"action": "start", "request": "aggiungi un saluto per Federico"},
        "aggiungi un saluto per Federico",
    )
    assert "Federico" not in str(seen)
    assert "NOMEUTENTE" in seen["a"]["request"]


# -- final review: results after a confirmation are Italian too -----------------------

EXECUTE_MODULES = (
    "pc_control", "desktop_control", "browser_control", "bugbounty", "assistant_tools",
)  # fmt: skip
# Fillers that matter for the shape of a result (anything else is the digit 3).
_FILL = {"args['action']": ["restart", "shut down"]}


def _expand(node) -> list[str] | None:
    """Every literal text a return expression can produce (None: not a literal)."""
    import itertools

    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            if isinstance(v, ast.Constant):
                parts.append([v.value])
            elif isinstance(v.value, ast.IfExp):  # f"{'now' if x else 'no longer'}"
                parts.append(_expand(v.value) or ["3"])
            else:
                parts.append(_FILL.get(ast.unparse(v.value), ["3"]))
        return ["".join(p) for p in itertools.product(*parts)]
    if isinstance(node, ast.IfExp):
        a, b = _expand(node.body), _expand(node.orelse)
        return None if a is None or b is None else a + b
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _expand(node.left), _expand(node.right)
        return None if a is None or b is None else [x + y for x in a for y in b]
    return None


def _execute_results() -> list[tuple[str, str]]:
    out = []
    for mod in EXECUTE_MODULES:
        tree = ast.parse((SERVER / f"{mod}.py").read_text(encoding="utf-8"))
        fn = next(
            n
            for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name == "execute"
        )
        for r in ast.walk(fn):  # nested helpers (browser) included
            if isinstance(r, ast.Return) and r.value is not None:
                out += [(mod, s) for s in _expand(r.value) or []]
    return out


def test_execute_scan_finds_the_results():
    found = _execute_results()
    assert len(found) >= 30
    assert ("pc_control", "Closed 3.") in found
    assert ("assistant_tools", "Okay, shut down in 5 seconds.") in found
    assert ("pc_control", "3 will now start with Windows.") in found


@pytest.mark.parametrize("mod,text", _execute_results())
def test_every_execute_result_is_localized(it, monkeypatch, mod, text):
    assert lang.localize(text) != text, f"{mod}: {text!r} stays English in Italian"
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert lang.localize(text) == text


def test_execute_results_sound_right(it):
    assert lang.localize("Closed Chrome.") == "Ho chiuso Chrome."
    assert lang.localize("Chrome will now start with Windows.") == (
        "Chrome ora si avvierà con Windows."
    )
    assert "non si avvierà più" in lang.localize(
        "Spotify will no longer start with Windows."
    )
    assert lang.localize(
        "Done. Deleted 12 temp files and freed about 85 MB. Files in use were skipped."
    ).startswith("Fatto. Ho eliminato 12 file temporanei")
    assert lang.localize("Asked Chrome to close; 1 process(es) are still running.") == (
        "Ho chiesto a Chrome di chiudersi; 1 processo è ancora in esecuzione."
    )
    assert lang.localize("Unknown action foo") == "Azione sconosciuta: foo"
    assert lang.localize("Refused: x is explicitly OUT of scope (*.x).").startswith(
        "Rifiutato"
    )


def test_failed_approved_action_is_italian(it, monkeypatch):
    from types import SimpleNamespace

    def boom(a, args):
        raise RuntimeError("accesso negato")

    mod = SimpleNamespace(__name__="m", execute=boom)
    monkeypatch.setattr(ultron_brain, "_modules", lambda: (mod,))
    monkeypatch.setattr(ultron_brain, "log_action", lambda *a, **k: None)
    draft = {"kind": "pc", "mod": "m", "action": "x", "args": {}, "say": "x"}
    out = ultron_brain._approved("c", draft, "sì")
    assert out == "Non ha funzionato: accesso negato"


def test_telegram_brief_gets_name_filled_locally(it, monkeypatch, tmp_path):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    (tmp_path / "config.toml").write_text(
        '[channel.telegram]\nallowed_chat_ids = "42"\n', encoding="utf-8"
    )
    monkeypatch.setattr(assistant_tools, "get_config_dir", lambda: tmp_path)
    sent = []
    monkeypatch.setattr(
        assistant_tools.httpx, "post", lambda url, json=None, **k: sent.append(json)
    )
    assistant_tools._telegram("☀️ Buongiorno NOMEUTENTE, oggi piove.")
    assert sent == [{"chat_id": "42", "text": "☀️ Buongiorno Federico, oggi piove."}]


def test_yes_regex_no_catastrophic_backtracking():
    """A looping Whisper transcript ("sì sì sì ...") must not freeze the matcher."""
    import time

    from ultron.server import ultron_brain as b

    for text in ("sì " * 40 + "x", "sì, " * 40 + "x", "si si " * 30):
        t0 = time.perf_counter()
        b._YES.match(text)
        assert time.perf_counter() - t0 < 0.5
    assert b._YES.match("sì sì")
    assert b._YES.match("sì, vai")
