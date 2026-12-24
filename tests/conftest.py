"""Shared fixtures: every test runs with an empty home of its own."""

from __future__ import annotations

import os
import shutil
import tempfile

import pytest

# Set before anything of Ultron is imported: some modules keep the path they read.
_HOME = tempfile.mkdtemp(prefix="ultron-test-home-")
os.environ["OPENJARVIS_HOME"] = _HOME

from ultron import local_only  # noqa: E402

# Starlette's TestClient sends "Host: testserver": count it as this PC.
local_only.LOCAL_HOSTS.add("testserver")


def pytest_unconfigure() -> None:
    shutil.rmtree(_HOME, ignore_errors=True)


@pytest.fixture(autouse=True)
def _home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENJARVIS_HOME", _HOME)


@pytest.fixture(autouse=True)
def _no_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    """No key of the developer's, and no provider still marked as down."""
    from ultron.server import llm

    for name, provider in llm.PROVIDERS.items():
        monkeypatch.delenv(provider.key, raising=False)
    for name in ("PROVIDER", "API_BASE", "BRAIN_MODEL", "PILOT_MODEL", "LOCAL"):
        monkeypatch.delenv(f"ULTRON_{name}", raising=False)
    monkeypatch.setattr(llm, "_DOWN", {})
    monkeypatch.setattr(llm, "_SLOW", {})


@pytest.fixture(autouse=True)
def _no_known_apps(monkeypatch: pytest.MonkeyPatch) -> None:
    """The list of installed apps is kept a while: never from one test to the next."""
    from ultron.server import pc_control

    monkeypatch.setattr(pc_control, "_APPS", {"at": -1e9, "found": {}})
    # As if just looked at and empty: this PC's own apps must not decide a test.
    monkeypatch.setattr(pc_control, "_STORE", {"at": float("inf"), "found": {}})


@pytest.fixture(autouse=True)
def _in_front(monkeypatch: pytest.MonkeyPatch):  # noqa: ANN202
    """Opening something looks for its window for seconds: never at the real ones."""
    from ultron.server import pc_control

    real = pc_control.in_front
    monkeypatch.setattr(
        pc_control, "in_front", lambda opener, target, **_: opener(target)
    )
    return real


@pytest.fixture
def real_in_front(_in_front, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    from ultron.server import pc_control

    monkeypatch.setattr(pc_control, "in_front", _in_front)
