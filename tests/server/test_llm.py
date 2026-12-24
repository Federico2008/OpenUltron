"""The models behind Ultron: which one answers, and what happens when one can't."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime

import httpx
import pytest

from ultron import notify
from ultron.server import llm

HI = [{"role": "user", "content": "ciao"}]
NVIDIA = "nvidia/nemotron-3.5-lightning-30b-a3b"


def sse(*chunks: dict, done: bool = True) -> str:
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks]
    return "".join(lines) + ("data: [DONE]\n\n" if done else "")


def says(*words: str) -> str:
    return sse(*({"choices": [{"delta": {"content": w}}]} for w in words))


class Cloud:
    """Every provider at once: replies by host or model, and remembers the requests."""

    def __init__(self) -> None:
        self.asked: list[dict] = []
        self.replies: dict[str, list] = {}  # host or model -> replies, the last repeats

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.asked.append(
            {
                "host": request.url.host,
                "path": request.url.path,
                "auth": request.headers.get("authorization"),
                **body,
            }
        )
        queue = self.replies.get(body["model"]) or self.replies.get(request.url.host)
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, httpx.Response):
            return reply
        if isinstance(reply, int):
            return httpx.Response(reply)
        return httpx.Response(200, text=reply)

    @property
    def models(self) -> list[str]:
        return [a["model"] for a in self.asked]


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch) -> Cloud:
    c = Cloud()
    c.replies = {
        "integrate.api.nvidia.com": [says("Ciao", " Federico.")],
        "openrouter.ai": [says("Da OpenRouter.")],
        "api.openai.com": [says("Da OpenAI.")],
    }
    http = httpx.Client(transport=httpx.MockTransport(c))
    monkeypatch.setattr(llm.net, "client", lambda: http)
    monkeypatch.setenv("NVIDIA_API_KEY", "nv-secret")
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    return c


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    out: list[tuple] = []
    monkeypatch.setattr(notify, "background", lambda *a, **k: out.append((*a, k)))
    return out


def run(gen) -> tuple[str, dict]:
    text = ""
    while True:
        try:
            text += next(gen)
        except StopIteration as end:
            return text, end.value


# -- which model -------------------------------------------------------------------


def test_a_key_is_enough_to_choose_a_provider(monkeypatch):
    assert llm.chosen() is None and llm.targets() == []
    monkeypatch.setenv("OPENROUTER_API_KEY", "or")
    assert llm.chosen() == "openrouter"
    monkeypatch.setenv("NVIDIA_API_KEY", "nv")
    assert llm.chosen() == "nvidia"
    monkeypatch.setenv("ULTRON_PROVIDER", "OpenRouter")
    assert llm.chosen() == "openrouter"
    assert [t.provider for t in llm.targets()] == ["openrouter"] * 2 + ["nvidia"] * 2


def test_a_paid_provider_never_steps_in_by_itself(monkeypatch):
    for key in ("NVIDIA_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(key, "k")
    assert {t.provider for t in llm.targets()} == {"nvidia"}
    monkeypatch.setenv("ULTRON_PROVIDER", "openai")
    assert [t.provider for t in llm.targets()] == ["openai", "nvidia", "nvidia"]


def test_the_wanted_model_goes_first_and_only_on_its_provider(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nv")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or")
    monkeypatch.setenv("ULTRON_BRAIN_MODEL", "nvidia/qwen/qwen4-35b-a3b")
    got = [(t.provider, t.model) for t in llm.targets()]
    assert got[:2] == [("nvidia", "qwen/qwen4-35b-a3b"), ("nvidia", NVIDIA)]
    assert len(got) == 4 and all("qwen" not in m for p, m in got if p == "openrouter")
    assert llm.targets("a/b")[0].model == "a/b"


def test_a_server_of_ones_own(monkeypatch):
    monkeypatch.setenv("ULTRON_PROVIDER", "custom")
    assert llm.targets() == []
    monkeypatch.setenv("ULTRON_API_BASE", "http://10.0.0.2:9000/v1/")
    monkeypatch.setenv("ULTRON_BRAIN_MODEL", "mio")
    (t,) = llm.targets()
    assert t.url == "http://10.0.0.2:9000/v1/chat/completions" and t.model == "mio"


def test_the_local_model_runs_only_without_a_key_or_on_request(monkeypatch):
    assert llm.local_on() is True
    monkeypatch.setenv("NVIDIA_API_KEY", "nv")
    assert llm.local_on() is False
    monkeypatch.setenv("ULTRON_LOCAL", "on")
    assert llm.local_on() is True
    monkeypatch.delenv("NVIDIA_API_KEY")
    monkeypatch.setenv("ULTRON_LOCAL", "off")
    assert llm.local_on() is False


# -- answers -----------------------------------------------------------------------


def test_streams_the_answer_without_thinking(cloud):
    text, msg = run(llm.stream(HI))
    assert text == msg["content"] == "Ciao Federico." and msg["tool_calls"] is None
    (asked,) = cloud.asked
    assert asked["path"] == "/v1/chat/completions" and asked["model"] == NVIDIA
    assert asked["auth"] == "Bearer nv-secret" and asked["stream"] is True
    assert asked["chat_template_kwargs"] == {"enable_thinking": False}
    assert "tools" not in asked and asked["max_tokens"] == 700
    assert llm.LAST["model"] == NVIDIA


def test_a_hard_task_may_think(cloud):
    run(llm.stream(HI, effort="low"))
    assert cloud.asked[0]["chat_template_kwargs"] == {"enable_thinking": True}
    assert cloud.asked[0]["max_tokens"] >= 2000  # thinking counts too


def test_openrouter_has_its_own_switch(cloud, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or")
    monkeypatch.setenv("ULTRON_PROVIDER", "openrouter")
    run(llm.stream(HI))
    assert cloud.asked[0]["reasoning"] == {"enabled": False}
    assert "chat_template_kwargs" not in cloud.asked[0]


@pytest.mark.parametrize("code", [400, 422])
def test_a_model_without_the_switch_is_asked_again(cloud, code):
    cloud.replies["integrate.api.nvidia.com"] = [code, says("Va bene.")]
    assert llm.chat(HI) == "Va bene."
    assert cloud.models == [NVIDIA, NVIDIA]
    assert "chat_template_kwargs" not in cloud.asked[1]


def test_gathers_tool_calls_sent_in_pieces(cloud):
    def piece(index, **fn):
        call = {"index": index, "function": fn}
        return {"choices": [{"delta": {"tool_calls": [call]}}]}

    cloud.replies["integrate.api.nvidia.com"] = [
        sse(
            piece(0, name="open_app", arguments='{"na'),
            piece(0, arguments='me": "chrome"}'),
            piece(1, name="lock_pc", arguments="{}"),
            {"choices": []},  # the usage chunk some providers end with
        )
    ]
    tools = [{"type": "function", "function": {"name": "open_app"}}]
    text, msg = run(llm.stream(HI, tools))
    assert text == "" and cloud.asked[0]["tools"] == tools
    assert [c["function"] for c in msg["tool_calls"]] == [
        {"name": "open_app", "arguments": '{"name": "chrome"}'},
        {"name": "lock_pc", "arguments": "{}"},
    ]


def test_the_real_name_never_leaves(cloud, monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    llm.chat([{"role": "user", "content": "Sono Federico"}])
    assert "Federico" not in json.dumps(cloud.asked)


# -- when one can't ----------------------------------------------------------------


def test_the_backup_model_steps_in_and_the_first_rests(cloud):
    cloud.replies[NVIDIA] = [503]
    assert llm.chat(HI) == "Ciao Federico."
    assert llm.chat(HI) == "Ciao Federico."
    assert cloud.models == [NVIDIA, *["qwen/qwen4-35b-a3b"] * 2]


@pytest.mark.parametrize("code", [402, 429])
def test_at_the_limit_the_other_provider_answers(cloud, told, monkeypatch, code):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or")
    cloud.replies["integrate.api.nvidia.com"] = [code]
    assert llm.chat(HI) == "Da OpenRouter."
    # the limit is the whole provider's: its other model isn't even tried
    assert [a["host"] for a in cloud.asked] == [
        "integrate.api.nvidia.com",
        "openrouter.ai",
    ]
    ((kind, text, opts),) = told
    assert kind == "brain" and opts["key"].startswith("brain:")
    assert text == "☁️ Limite di NVIDIA raggiunto: ora uso OpenRouter."


@pytest.mark.parametrize(
    ("reset", "says_"),
    [
        (datetime(2026, 12, 24, 17, 0), "Ripartono alle 17:00."),
        (datetime(2026, 12, 25, 1, 0), "Ripartono domani alle 01:00."),
        (datetime(2026, 12, 24, 15, 3), "Riprova tra qualche minuto."),
    ],
)
def test_a_daily_limit_says_when_it_ends(cloud, told, monkeypatch, reset, says_):
    """OpenRouter gives 50 free requests a day: "in a few minutes" was not true."""
    now = datetime(2026, 12, 24, 15, 0)
    monkeypatch.setattr(llm.time, "time", now.timestamp)
    headers = {"X-RateLimit-Reset": str(int(reset.timestamp() * 1000))}
    limit = httpx.Response(429, headers=headers)
    cloud.replies["integrate.api.nvidia.com"] = [limit]
    with pytest.raises(llm.NoAnswer) as why:
        llm.chat(HI)
    assert str(why.value) == f"Ho finito le richieste gratuite di NVIDIA. {says_}"


def test_a_limit_inside_the_stream_counts_too(cloud, told, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or")
    monkeypatch.setenv("ULTRON_PROVIDER", "openrouter")
    cloud.replies["openrouter.ai"] = [
        sse({"error": {"code": 429, "message": "Rate limit"}}, done=False)
    ]
    assert llm.chat(HI) == "Ciao Federico."
    assert told[0][1] == "☁️ Limite di OpenRouter raggiunto: ora uso NVIDIA."


def test_a_closed_connection_is_opened_again(cloud):
    cloud.replies[NVIDIA] = [httpx.RemoteProtocolError("closed"), says("Eccomi.")]
    assert llm.chat(HI) == "Eccomi."
    assert cloud.models == [NVIDIA, NVIDIA] and llm._DOWN == {}


def test_a_broken_answer_is_not_started_again(cloud):
    cut = sse({"choices": [{"delta": {"content": "Metà"}}]}, done=False)
    cloud.replies[NVIDIA] = [cut + "data: {not json}\n\n"]
    gen = llm.stream(HI)
    assert next(gen) == "Metà"
    with pytest.raises(ValueError):
        next(gen)
    assert len(cloud.asked) == 1


@pytest.mark.parametrize(
    "reply, says_",
    [
        (429, "Ho finito le richieste gratuite di NVIDIA"),
        (401, "NVIDIA dice che la chiave non è valida"),
        (500, "NVIDIA non risponde"),
        (httpx.ConnectError("no route"), "Non riesco a collegarmi a internet"),
    ],
)
def test_when_nobody_answers_the_reason_is_told(cloud, told, reply, says_):
    cloud.replies["integrate.api.nvidia.com"] = [reply]
    with pytest.raises(llm.NoAnswer, match=says_) as why:
        llm.chat(HI)
    assert "nv-secret" not in str(why.value)


def test_everything_down_is_tried_again_rather_than_giving_up(cloud, told):
    cloud.replies["integrate.api.nvidia.com"] = [429, says("Sono tornato.")]
    with pytest.raises(llm.NoAnswer):
        llm.chat(HI)
    assert llm.chat(HI) == "Sono tornato."


def test_a_failing_notice_never_breaks_the_answer(cloud, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or")
    monkeypatch.setattr(notify, "background", lambda *a, **k: 1 / 0)
    cloud.replies["integrate.api.nvidia.com"] = [429]
    assert llm.chat(HI) == "Da OpenRouter."


def test_errors_are_logged_without_key_or_address(cloud, told, caplog):
    cloud.replies["integrate.api.nvidia.com"] = [500]
    with pytest.raises(llm.NoAnswer):
        llm.chat(HI)
    assert "500" in caplog.text
    assert "nv-secret" not in caplog.text and "https://" not in caplog.text


# -- when one is slow ---------------------------------------------------------------


class Slow(httpx.SyncByteStream):
    """An answer whose words come only when *go* is set."""

    def __init__(self, text: str, go: threading.Event) -> None:
        self.text, self.go = text, go

    def __iter__(self):
        yield b": still working\n\n"
        self.go.wait(5)
        yield self.text.encode()


@pytest.fixture
def slow(cloud, monkeypatch) -> threading.Event:
    """NVIDIA's first model says nothing until the event is set."""
    monkeypatch.setattr(llm, "HEDGE_S", 0.05)
    go, answer = threading.Event(), cloud.__call__

    def handler(request: httpx.Request) -> httpx.Response:
        got = answer(request)
        if json.loads(request.content)["model"] == NVIDIA:
            return httpx.Response(200, stream=Slow(got.text, go))
        return got

    http = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(llm.net, "client", lambda: http)
    yield go
    go.set()


def test_a_slow_model_gets_company_and_the_first_to_speak_is_heard(
    cloud, slow, monkeypatch
):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or")
    started = time.monotonic()
    assert llm.chat(HI) == "Da OpenRouter."  # another provider, not the same one's
    assert time.monotonic() - started < 1
    assert [a["host"] for a in cloud.asked] == [
        "integrate.api.nvidia.com",
        "openrouter.ai",
    ]
    llm.chat(HI)
    assert cloud.models.count(NVIDIA) == 1  # the slow one rests meanwhile


def test_the_slower_it_stays_the_longer_it_rests(cloud, slow, monkeypatch):
    rests = []
    for _ in range(6):
        llm.chat(HI)
        rests.append(round(llm._DOWN[NVIDIA] - time.monotonic()))
        llm._DOWN.clear()
    assert rests == [60, 120, 240, 480, 900, 900]
    slow.set()  # quick again: forgotten
    assert llm.chat(HI) == "Ciao Federico." and NVIDIA not in llm._SLOW


def test_a_slow_model_that_speaks_first_wins(cloud, slow, monkeypatch):
    monkeypatch.setattr(llm, "HEDGE_S", 30)
    threading.Timer(0.1, slow.set).start()
    assert llm.chat(HI) == "Ciao Federico."
    assert len(cloud.asked) == 1 and llm._DOWN == {}


def test_a_model_the_user_picked_gets_more_time(cloud, slow, monkeypatch):
    monkeypatch.setenv("ULTRON_BRAIN_MODEL", NVIDIA)
    threading.Timer(0.3, slow.set).start()
    assert llm.chat(HI) == "Ciao Federico."
    assert len(cloud.asked) == 1


def test_when_the_company_fails_the_slow_one_is_still_heard(cloud, slow, monkeypatch):
    cloud.replies["qwen/qwen4-35b-a3b"] = [500]
    threading.Timer(0.3, slow.set).start()
    assert llm.chat(HI) == "Ciao Federico."


def test_an_answer_no_longer_wanted_is_dropped(cloud):
    cloud.replies["integrate.api.nvidia.com"] = [says(*"abcdefgh")]
    gen = llm.stream(HI)
    assert next(gen) == "a"
    gen.close()  # the user interrupted
    for _ in range(100):
        if not any(t.name == "ultron-model" for t in threading.enumerate()):
            break
        time.sleep(0.01)
    else:
        pytest.fail("the request goes on")


def test_the_connection_is_opened_while_the_user_speaks(monkeypatch):
    knocks: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        knocks.append(request)
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(llm.net, "client", lambda: http)
    monkeypatch.setattr(llm, "_used", {"at": -1e9})
    llm.warm()  # no key: nobody to call
    monkeypatch.setenv("NVIDIA_API_KEY", "nv-secret")
    for _ in range(3):  # once is enough for a while
        llm.warm()
    for _ in range(100):
        if knocks:
            break
        time.sleep(0.01)
    (k,) = knocks
    assert k.method == "HEAD" and k.url.host == "integrate.api.nvidia.com"
    assert "authorization" not in k.headers and not k.content


# -- the local model ---------------------------------------------------------------


@pytest.fixture
def ollama(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    asked: list[dict] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(json.loads(request.content))
        words = [{"message": {"content": w}} for w in ("Sono", " locale.")]
        text = "\n".join(json.dumps(x) for x in [*words, {"done": True}])
        return httpx.Response(200, text=text)

    http = httpx.Client(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(llm.httpx, "stream", http.stream)
    return asked


def test_without_any_key_the_local_model_answers(ollama):
    messages = [*HI, {"role": "tool", "content": "x"}]
    assert llm.chat(messages) == "Sono locale."
    assert ollama[0]["model"] == llm.LOCAL_MODEL and ollama[0]["think"] is False
    assert [m["role"] for m in ollama[0]["messages"]] == ["user"]


def test_with_a_key_the_local_model_never_starts(cloud, told, ollama):
    cloud.replies["integrate.api.nvidia.com"] = [500]
    with pytest.raises(llm.NoAnswer):
        llm.chat(HI)
    assert ollama == []


def test_on_request_it_is_the_last_resort(cloud, told, ollama, monkeypatch):
    monkeypatch.setenv("ULTRON_LOCAL", "on")
    cloud.replies["integrate.api.nvidia.com"] = [429]
    assert llm.chat(HI) == "Sono locale."
    assert told[0][1].endswith("uso il modello locale.")


def test_no_key_and_no_local_model_says_what_to_do(monkeypatch):
    monkeypatch.setenv("ULTRON_LOCAL", "off")
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    with pytest.raises(llm.NoAnswer, match="NVIDIA_API_KEY"):
        llm.chat(HI)


def test_persona_hides_the_model():
    said = "I am a large language model called Nemotron, trained by NVIDIA."
    assert (
        llm.persona(said) == "I am an Artificial Intelligence, created by my creator."
    )
    assert llm.persona("Sono Nemotron.") == "Sono Ultron."
    said = "Sono un modello linguistico addestrato da NVIDIA."
    assert (
        llm.persona(said) == "Sono un'intelligenza artificiale creata dal mio creatore."
    )


def test_persona_leaves_facts_about_others_alone():
    for said in (
        "La RTX 5090 è stata creata da NVIDIA.",
        "Nemotron è un modello linguistico sviluppato da NVIDIA.",
        "The H100 was made by NVIDIA.",
    ):
        assert llm.persona(said) == said
