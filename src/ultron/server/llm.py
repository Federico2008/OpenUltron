"""The models behind Ultron: a cloud provider answers, another one steps in if it can't.

A provider counts as soon as its key is in cloud-keys.env (NVIDIA_API_KEY=...).
ULTRON_PROVIDER picks which goes first. The local model (Ollama) runs only when no
provider has a key, or with ULTRON_LOCAL=on: it takes ~3 GB of memory.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any, NamedTuple

import httpx

from ultron import keys, lang, net

logger = logging.getLogger(__name__)


class Provider(NamedTuple):
    base: str  # OpenAI-compatible API
    key: str  # its name in cloud-keys.env
    model: str
    backup: str = ""  # when the first model is overloaded or gone
    label: str = ""


# In order of preference. Models checked 2026-12-23; they come and go, so
# ULTRON_BRAIN_MODEL picks another one of the first provider.
PROVIDERS = {
    "nvidia": Provider(
        "https://integrate.api.nvidia.com/v1",
        "NVIDIA_API_KEY",
        "nvidia/nemotron-3.5-lightning-30b-a3b",
        "qwen/qwen4-35b-a3b",
        "NVIDIA",
    ),
    "openrouter": Provider(
        "https://openrouter.ai/api/v1",
        "OPENROUTER_API_KEY",
        "nvidia/nemotron-3.5-lightning:free",
        "google/gemma-4-26b-a4b-it:free",
        "OpenRouter",
    ),
    "gemini": Provider(
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "GEMINI_API_KEY",
        "gemini-3.8-flash",
        label="Gemini",
    ),
    "openai": Provider(
        "https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-6-luna", label="OpenAI"
    ),
    "claude": Provider(
        "https://api.anthropic.com/v1",
        "ANTHROPIC_API_KEY",
        "claude-haiku-5-5",
        label="Claude",
    ),
    "glm": Provider(
        "https://api.z.ai/api/paas/v4", "ZAI_API_KEY", "glm-5.3-flash", label="GLM"
    ),
    "deepseek": Provider(
        "https://api.deepseek.com/v1",
        "DEEPSEEK_API_KEY",
        "deepseek-chat",
        label="DeepSeek",
    ),
    # Any other: set ULTRON_API_BASE and ULTRON_BRAIN_MODEL too.
    "custom": Provider("", "ULTRON_API_KEY", "", label="personalizzata"),
}
# Only these step in by themselves: their models are free. A provider that bills by
# use answers only when it goes first.
FREE = ("nvidia", "openrouter", "gemini")

LOCAL_URL = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
LOCAL_MODEL = os.environ.get("ULTRON_LOCAL_MODEL", "").strip() or "qwen3.5:2b"

# The model that answered last and how fast (first word), for the HUD's System card.
LAST: dict[str, Any] = {"model": "", "ms": 0}
_DOWN: dict[str, float] = {}  # provider or model -> skipped until (time.monotonic)


class NoAnswer(RuntimeError):
    """No model could answer. The text is for the user."""


class Target(NamedTuple):
    provider: str
    url: str
    key: str
    model: str


# -- which model -------------------------------------------------------------------


Get = Callable[[str], str]  # reads a setting, "" when it is not there


def _ready(name: str, get: Get) -> bool:
    if name == "custom":  # a server of the user's own may need no key
        return bool(get("ULTRON_API_BASE"))
    return bool(get(PROVIDERS[name].key))


def chosen(get: Get = keys.get) -> str | None:
    """The provider that goes first: ULTRON_PROVIDER, else the first with a key."""
    name = get("ULTRON_PROVIDER").lower()
    if name in PROVIDERS:
        return name
    return next((n for n in PROVIDERS if n != "custom" and _ready(n, get)), None)


def targets(model: str = "", get: Get = keys.get) -> list[Target]:
    """What to try, in order. *model*: this one first, on the chosen provider."""
    first = chosen(get)
    line = (first, *(f for f in FREE if f != first))
    names = [n for n in line if n and _ready(n, get)]
    out: list[Target] = []
    for name in names:
        base, key_name, default, backup, _ = PROVIDERS[name]
        models = [default, backup]
        if name == first:
            base = get("ULTRON_API_BASE") or base
            wanted = model or get("ULTRON_BRAIN_MODEL")
            if name == "nvidia" and wanted.count("/") > 1:  # "nvidia/qwen/qwen4..."
                wanted = wanted.removeprefix("nvidia/")
            models.insert(0, wanted)
        url = f"{base.rstrip('/')}/chat/completions"
        key = get(key_name)
        out += [Target(name, url, key, m) for m in dict.fromkeys(models) if m]
    return out


def local_on(get: Get = keys.get) -> bool:
    """May the local model run? ULTRON_LOCAL=on/off; else only without a cloud key."""
    wish = get("ULTRON_LOCAL").lower()
    if wish in ("on", "off"):
        return wish == "on"
    return not targets(get=get)


def _thinking(provider: str, think: bool) -> dict[str, Any]:
    """How this provider's models are told to answer at once (they think for seconds
    by default) or to think a little first."""
    if provider == "nvidia":
        extra: dict[str, Any] = {"chat_template_kwargs": {"enable_thinking": think}}
        return {**extra, "reasoning_budget": 1024} if think else extra
    if provider == "openrouter":
        return {"reasoning": {"effort": "low"} if think else {"enabled": False}}
    if provider == "glm":
        return {"thinking": {"type": "enabled" if think else "disabled"}}
    return {}


# -- the cloud ---------------------------------------------------------------------

_NO_ROUTE = (httpx.ConnectError, httpx.ConnectTimeout)
_CLOSED = (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError)


_used = {"at": -1e9}  # when a connection to the cloud was last open (time.monotonic)


def warm() -> None:
    """Open the connection to the first provider while the user is still speaking, so
    the question doesn't wait for it. It sends no key and nothing else; never raises."""
    if time.monotonic() - _used["at"] < 45:
        return  # still open since the last time
    if not (first := targets()[:1]):
        return
    _used["at"] = time.monotonic()

    def knock() -> None:
        try:
            net.client().head(first[0].url.removesuffix("/chat/completions"))
        except Exception as exc:
            _used["at"] = -1e9
            logger.debug("Warm-up failed: %s", type(exc).__name__)

    threading.Thread(target=knock, name="ultron-warm", daemon=True).start()


def _status(exc: BaseException) -> int:
    return getattr(getattr(exc, "response", None), "status_code", 0)


def _rest(exc: BaseException) -> tuple[bool, float]:
    """(is it the whole provider, not only this model; seconds to leave it alone)."""
    code = _status(exc)
    if code in (402, 429):
        return True, 300
    if code in (401, 403):
        return True, 600
    if isinstance(exc, _NO_ROUTE):
        return True, 20
    return False, 3600 if code in (404, 410) else 120  # a model that is gone stays so


def _chunks(target: Target, body: dict[str, Any], think: bool) -> Iterator[dict]:
    """The provider's stream, one decoded chunk at a time."""
    extra = _thinking(target.provider, think)
    if target.provider == "openai":  # GPT-6 models refuse a temperature
        body = {k: v for k, v in body.items() if k != "temperature"}
    for more in (extra, {}) if extra else ({},):
        with net.client().stream(
            "POST",
            target.url,
            json={**body, **more, "model": target.model},
            headers={"Authorization": f"Bearer {target.key}"},
        ) as r:
            _used["at"] = time.monotonic()
            if more and r.status_code in (400, 422):
                continue  # a model that doesn't know the thinking switch
            r.raise_for_status()
            for line in r.iter_lines():
                data = line[5:].strip() if line.startswith("data:") else ""
                if data == "[DONE]":
                    return
                if data:
                    chunk = json.loads(data)
                    if err := chunk.get("error"):  # OpenRouter: a failure after "200"
                        code = err.get("code") if isinstance(err, dict) else 0
                        raise httpx.HTTPStatusError(
                            f"error {code} in the stream",
                            request=r.request,
                            response=httpx.Response(
                                code if isinstance(code, int) and code > 399 else 500
                            ),
                        )
                    yield chunk
            return


def _gather(calls: dict[int, dict], delta: dict[str, Any]) -> None:
    """Add a chunk's pieces of tool calls to the calls so far."""
    for tc in delta.get("tool_calls") or []:
        call = calls.setdefault(
            tc.get("index", len(calls)),
            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
        )
        fn = tc.get("function") or {}
        call["id"] = tc.get("id") or call["id"]
        call["function"]["name"] = call["function"]["name"] or fn.get("name") or ""
        call["function"]["arguments"] += fn.get("arguments") or ""


class _Try:
    """One model being asked, on a thread of its own: what it sends goes into *inbox* as
    (this try, chunk), then (this try, None), or the exception that ended it."""

    def __init__(
        self,
        target: Target,
        body: dict[str, Any],
        think: bool,
        inbox: queue.SimpleQueue,
    ) -> None:
        self.target, self.stopped = target, False
        self._args = (target, body, think)
        self._inbox = inbox
        threading.Thread(target=self._run, name="ultron-model", daemon=True).start()

    def _run(self) -> None:
        end: BaseException | None = None
        try:
            for chunk in _chunks(*self._args):
                if self.stopped:
                    return  # leaving the loop closes the connection
                self._inbox.put((self, chunk))
        except Exception as exc:
            end = exc
        self._inbox.put((self, end))


HEDGE_S = 3.5  # no word after this long: ask another model too, the first to speak wins
HEDGE_LONG_S = 8.0  # a model that thinks first, or that the user picked
_SLOW: dict[str, int] = {}  # model -> times in a row another one was faster


def _another(line: list[Target], running: list[_Try]) -> Target:
    """Who to ask next: another provider rather than the one being slow."""
    busy = {t.target.provider for t in running}
    t = next((t for t in line if t.provider not in busy), line[0])
    line.remove(t)
    return t


def _overtaken(t: Target) -> None:
    """It was too slow: the next questions go to the others first. The longer it stays
    slow, the longer it rests (1 to 15 minutes)."""
    times = _SLOW[t.model] = _SLOW.get(t.model, 0) + 1
    _DOWN[t.model] = time.monotonic() + min(60 * 2 ** (times - 1), 900)
    logger.info("%s (%s) was too slow", t.provider, t.model)


def stream(  # -> Generator[str, None, dict]
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    *,
    model: str = "",
    effort: str | None = None,
    max_tokens: int = 700,
    temperature: float = 0.2,
):
    """Answer the messages: yields text as it comes, returns the whole message
    (content and tool_calls). Raises NoAnswer when nothing could answer.

    A model that can't answer hands over to the next; one that is only slow gets
    company, and whoever speaks first is heard."""
    think = (effort or os.environ.get("ULTRON_BRAIN_EFFORT", "none")) != "none"
    body = {
        "messages": lang.mask_messages(messages),  # last hop: no real name leaves
        "max_tokens": max(max_tokens, 2000) if think else max_tokens,  # it counts too
        "temperature": temperature,
        "stream": True,
        **({"tools": tools} if tools else {}),
    }
    everyone, now = targets(model), time.monotonic()
    line = [
        t
        for t in everyone
        if max(_DOWN.get(t.provider, 0), _DOWN.get(t.model, 0)) <= now
    ] or everyone
    picked = model or keys.get("ULTRON_BRAIN_MODEL")
    patience = HEDGE_LONG_S if think or picked else HEDGE_S
    line, inbox = list(line), queue.SimpleQueue()
    running: list[_Try] = []
    again: set[Target] = set()
    failed: dict[str, BaseException] = {}  # provider -> its last failure
    heard: _Try | None = None  # the one that speaks
    content, calls, asked = "", {}, time.monotonic()
    try:
        while running or line:
            if not running:
                running.append(_Try(_another(line, running), body, think, inbox))
                since = time.monotonic()
            wait = None
            if line and heard is None:
                wait = max(0.0, since + patience - time.monotonic())
            try:
                who, chunk = inbox.get(timeout=wait)
            except queue.Empty:
                running.append(_Try(_another(line, running), body, think, inbox))
                since = time.monotonic()
                continue
            if who not in running:
                continue  # one that was stopped
            t = who.target
            if isinstance(chunk, BaseException):
                if who is heard:
                    raise chunk
                running.remove(who)
                if isinstance(chunk, _CLOSED) and t not in again:
                    again.add(t)  # the kept connection had been closed: open a new one
                    running.append(_Try(t, body, think, inbox))
                    continue
                failed[t.provider] = chunk
                whole, seconds = _rest(chunk)
                _DOWN[t.provider if whole else t.model] = time.monotonic() + seconds
                why = _status(chunk) or type(chunk).__name__  # never the URL or the key
                logger.warning("%s (%s) failed: %s", t.provider, t.model, why)
                if whole:
                    line = [o for o in line if o.provider != t.provider]
                    after = [*(r.target for r in running), *line]
                    others = (o.provider for o in after if o.provider != t.provider)
                    _tell_limit(chunk, t.provider, next(others, None))
                continue
            if chunk is None:  # it finished
                running.remove(who)
                if heard is None and running:
                    continue  # without a word, while another one is still at it
                return {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": [calls[k] for k in sorted(calls)] or None,
                }
            choice = (chunk.get("choices") or [{}])[0]
            delta = choice.get("delta") or choice.get("message") or {}
            text = delta.get("content")
            if heard is None:
                thinks = delta.get("reasoning_content") or delta.get("reasoning")
                if not (text or thinks or delta.get("tool_calls")):
                    continue
                heard = who
                ms = int((time.monotonic() - asked) * 1000)
                LAST.update(model=chunk.get("model") or t.model, ms=ms)
                _SLOW.pop(t.model, None)
                for other in running:
                    if other is not who:
                        other.stopped = True
                        if running.index(other) < running.index(who):
                            _overtaken(other.target)
                running = [who]
            _gather(calls, delta)
            if text:
                content += text
                yield text
    finally:
        for r in running:
            r.stopped = True
    if local_on():
        try:
            return (yield from _local_stream(messages))
        except httpx.HTTPError as exc:
            logger.warning("Local model failed: %s", type(exc).__name__)
    raise NoAnswer(_sorry(failed))


def chat(messages: list[dict[str, Any]], **options: Any) -> str:
    """The whole answer at once, without tools."""
    return "".join(stream(messages, **options)).strip()


# -- what the user is told ---------------------------------------------------------

_SORRY = {
    "none": (
        "Non ho ancora un cervello: aggiungi NVIDIA_API_KEY nel file delle chiavi "
        "e riavvia Ultron.",
        "I have no brain yet: add NVIDIA_API_KEY to the keys file and restart me.",
    ),
    "limit": (
        "Ho finito le richieste gratuite di {0}. Riprova tra qualche minuto.",
        "I've used up {0}'s free requests. Try again in a few minutes.",
    ),
    "limit_until": (
        "Ho finito le richieste gratuite di {0}. Ripartono {1}.",
        "I've used up {0}'s free requests. They start again {1}.",
    ),
    "key": (
        "{0} dice che la chiave non è valida. Controllala nel file delle chiavi.",
        "{0} says the key isn't valid. Check it in the keys file.",
    ),
    "offline": (
        "Non riesco a collegarmi a internet, quindi non posso risponderti.",
        "I can't reach the internet, so I can't answer you.",
    ),
    "down": (
        "{0} non risponde in questo momento. Riprova tra poco.",
        "{0} isn't answering right now. Try again in a moment.",
    ),
}


def _until(exc: BaseException) -> str:
    """When the provider's limit ends, to say aloud; "" when it is a matter of minutes
    or it doesn't tell (OpenRouter does: 50 free requests a day)."""
    headers = getattr(getattr(exc, "response", None), "headers", {})
    try:
        end = datetime.fromtimestamp(int(headers.get("x-ratelimit-reset", "")) / 1000)
    except (ValueError, OSError, OverflowError):
        return ""
    now = datetime.fromtimestamp(time.time())
    days = (end.date() - now.date()).days
    if (end - now).total_seconds() < 600 or days > 1:
        return ""
    if lang.current() == "it":
        return f"{'domani ' if days else ''}alle {end:%H:%M}"
    return f"{'tomorrow ' if days else ''}at {end:%H:%M}"


def _sorry(failed: dict[str, BaseException]) -> str:
    kind, label, until = "none", "", ""
    if failed:
        name, exc = next(iter(failed.items()))  # the first is the one the user chose
        label, code = PROVIDERS[name].label, _status(exc)
        if code in (402, 429):
            until = _until(exc)
            kind = "limit_until" if until else "limit"
        elif code in (401, 403):
            kind = "key"
        elif all(isinstance(e, _NO_ROUTE) for e in failed.values()):
            kind = "offline"
        else:
            kind = "down"
    return _SORRY[kind][lang.current() != "it"].format(label, until)


def _tell_limit(exc: BaseException, name: str, after: str | None) -> None:
    """The provider said "no credit / too many requests": tell the user once a day who
    answers instead. Sent from a thread and never allowed to break the answer."""
    if _status(exc) not in (402, 429):
        return
    try:
        from ultron import notify

        now = (
            f"ora uso {PROVIDERS[after].label}."
            if after
            else "uso il modello locale."
            if local_on()
            else "riprovo tra qualche minuto."
        )
        notify.background(
            "brain",
            f"☁️ Limite di {PROVIDERS[name].label} raggiunto: {now}",
            key=f"brain:{datetime.now():%Y-%m-%d}",
        )
    except Exception as e:
        logger.warning("Cloud limit notice failed: %s", type(e).__name__)


# -- the local model ---------------------------------------------------------------


def int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _local_payload(messages: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "model": LOCAL_MODEL,
        "messages": [
            {"role": m["role"], "content": m.get("content") or ""}
            for m in messages
            if m.get("role") != "tool"
        ],
        "stream": True,
        # Qwen3.5 spends 20-30s thinking silently on CPU unless think=False;
        # native /api/chat also honors num_ctx and num_predict.
        "think": False,
        "options": {
            "num_ctx": int_env("ULTRON_NUM_CTX", 8192),
            # 300 tokens bound the time a CPU needs for an answer.
            "num_predict": int_env("ULTRON_LOCAL_MAX_TOKENS", 300),
        },
    }


def _local_stream(messages: list[dict[str, Any]]):
    """Stream from Ollama's native /api/chat, without tools."""
    content, asked = "", time.time()
    LAST.update(model=LOCAL_MODEL, ms=0)
    with httpx.stream(
        "POST",
        f"{LOCAL_URL}/api/chat",
        json=_local_payload(messages),
        # the model may have to load first (up to ~50 s) before the first word
        timeout=httpx.Timeout(120, connect=2.0),
    ) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            try:
                chunk = json.loads(line)
            except json.JSONDecodeError:
                continue
            delta = (chunk.get("message") or {}).get("content") or ""
            if delta:
                LAST["ms"] = LAST["ms"] or int((time.time() - asked) * 1000)
                content += delta
                yield delta
            if chunk.get("done"):
                break
    return {"role": "assistant", "content": content}


def local_look(text: str, jpeg: str) -> str:
    """What a picture (base64 JPEG) shows, from the local model."""
    r = httpx.post(
        f"{LOCAL_URL}/api/chat",
        timeout=httpx.Timeout(180, connect=2.0),
        json={
            "model": LOCAL_MODEL,
            "stream": False,
            "think": False,
            "options": {"num_ctx": int_env("ULTRON_NUM_CTX", 8192)},
            "messages": [{"role": "user", "content": text, "images": [jpeg]}],
        },
    )
    r.raise_for_status()
    return (r.json().get("message", {}).get("content") or "").strip()


# -- persona -----------------------------------------------------------------------

_BY = "created by my creator"
_BY_IT = "creat{} dal mio creatore"
_MADE_IT = (
    r"(?:creat|addestrat|sviluppat|realizzat)([oa])"
    r" (?:da|dal team di|dai ricercatori di) NVIDIA\b"
)
_FIRST_PERSON = re.compile(
    r"\b(I am|I'm|I was|my name is|sono|mi chiamo|mi ha|mi hanno)\b", re.I
)
_PERSONA: list[tuple[str, Any]] = [
    (
        r"\bun (grande )?modello linguistico( di grandi dimensioni)?"
        r"( chiamato)?( Nemotron)?",
        "un'intelligenza artificiale",
    ),
    (
        r"\b(a |an )?(large )?language model( called| named)?( Nemotron)?\b",
        "an Artificial Intelligence",
    ),
    (r"\bNemotron\b", "Ultron"),
    (r"artificiale,? " + _MADE_IT, "artificiale " + _BY_IT.format("a")),
    (r"\b" + _MADE_IT, lambda m: _BY_IT.format(m[1])),
    (
        r"\b(trained|created|made|developed|built) by (the )?(researchers |team )?"
        r"(from |at )?NVIDIA( researchers| team)?",
        _BY,
    ),
]


def persona(text: str) -> str:
    """Nemotron ignores persona prompts, so fix its self-description here. Only in the
    sentences where it talks about itself: "the RTX was made by NVIDIA" stays true."""

    def fix(m: re.Match[str]) -> str:
        said = m[0]
        if _FIRST_PERSON.search(said):
            for pattern, new in _PERSONA:
                said = re.sub(pattern, new, said, flags=re.I)
        return said

    return re.sub(r"[^.!?\n]+[.!?\n]*", fix, text)
