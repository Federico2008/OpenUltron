"""Tests for ultron.startup_checks (configuration checks of the startup checklist)."""

from __future__ import annotations

import sys
import types

import httpx
import pytest

from ultron.startup_checks import (
    BLOCKING,
    check_keys,
    check_provider,
    check_python,
    read_keys,
)

FAKE_PROVIDERS = {
    "gemini": ("https://gen.example/v1beta/openai", "GEMINI_API_KEY", "m"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "m"),
    "custom": ("", "ULTRON_API_KEY", ""),
}


@pytest.fixture(autouse=True)
def fake_brain(monkeypatch):
    """ultron_brain needs fastapi & co: use a stand-in so tests run on any install."""
    mod = types.ModuleType("ultron.server.ultron_brain")
    mod.PROVIDERS = FAKE_PROVIDERS
    monkeypatch.setitem(sys.modules, "ultron.server.ultron_brain", mod)


class _Resp:
    def __init__(self, code):
        self.status_code = code


class FakeHttp:
    def __init__(self, codes=None, default=200, raise_=None):
        self.codes, self.default, self.raise_ = codes or {}, default, raise_
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append({"url": url, "headers": headers or {}, "timeout": timeout})
        if self.raise_:
            raise self.raise_
        return _Resp(self.codes.get(url, self.default))


def test_blocking_set():
    assert BLOCKING == {"python", "server"}


def test_read_keys_last_nonempty_wins_and_bom(tmp_path):
    p = tmp_path / "k.env"
    p.write_bytes(
        "\ufeffULTRON_PROVIDER=nvidia\n# x\nULTRON_PROVIDER=openrouter\nA= \n".encode()
    )
    assert read_keys(p) == {"ULTRON_PROVIDER": "openrouter"}


def test_read_keys_missing_file(tmp_path):
    assert read_keys(tmp_path / "nope.env") == {}


def test_check_keys_missing_file(tmp_path):
    r = check_keys(tmp_path / "nope.env")
    assert r.status == "fail" and "cloud-keys.env" in r.todo and r.fix == "open_keys"


def test_check_keys_provider_without_key(tmp_path):
    p = tmp_path / "k.env"
    p.write_text("ULTRON_PROVIDER=openrouter\n", encoding="utf-8")
    r = check_keys(p)
    assert r.status == "fail" and "OPENROUTER_API_KEY" in r.todo


def test_check_keys_ok(tmp_path):
    p = tmp_path / "k.env"
    p.write_text(
        "ULTRON_PROVIDER=openrouter\nOPENROUTER_API_KEY=abc\n", encoding="utf-8"
    )
    assert check_keys(p).status == "ok"


@pytest.mark.parametrize(
    "code,status,text",
    [
        (200, "ok", ""),
        (401, "fail", "chiave sbagliata o revocata"),
        (403, "fail", "chiave sbagliata o revocata"),
        (402, "warn", "credito o limite esaurito"),
        (429, "warn", "credito o limite esaurito"),
    ],
)
def test_check_provider_openrouter(code, status, text):
    http = FakeHttp({"https://openrouter.ai/api/v1/key": code})
    r = check_provider(
        {"ULTRON_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "sk-or-SECRET"}, http
    )
    assert r.status == status and text in r.why
    assert "SECRET" not in r.detail + r.why + r.todo
    assert http.calls[0]["timeout"] == 5
    assert http.calls[0]["headers"]["Authorization"] == "Bearer sk-or-SECRET"


def test_check_provider_offline_is_warning():
    r = check_provider(
        {"ULTRON_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "x"},
        FakeHttp(raise_=httpx.ConnectError("x")),
    )
    assert r.status == "warn" and "internet" in r.why


def test_check_provider_title_names_provider():
    http = FakeHttp(default=200)
    r = check_provider({"ULTRON_PROVIDER": "gemini", "GEMINI_API_KEY": "x"}, http)
    assert r.title == "Chiave Gemini valida"
    assert http.calls[0]["url"] == "https://gen.example/v1beta/openai/models"


def test_check_provider_none_configured():
    http = FakeHttp()
    r = check_provider({}, http)
    assert r.status == "warn" and "Nessun cervello cloud configurato" in r.why
    assert http.calls == []


def test_check_provider_omniroute_only_no_http():
    http = FakeHttp()
    r = check_provider({"OMNIROUTE_API_KEY": "SECRET"}, http)
    assert r.status == "ok" and "SECRET" not in r.why + r.detail
    assert http.calls == []


def test_check_provider_missing_key_warns():
    r = check_provider({"ULTRON_PROVIDER": "gemini"}, FakeHttp())
    assert r.status == "warn"


def test_check_python_reports_import_failure(monkeypatch):
    monkeypatch.setitem(sys.modules, "ultron.ultron_desktop", None)  # import raises
    r = check_python()
    assert r.status == "fail" and "uv sync" in r.todo and r.detail


def test_check_python_ok(monkeypatch):
    monkeypatch.setitem(sys.modules, "ultron.ultron_desktop", types.ModuleType("x"))
    assert check_python().status == "ok"
