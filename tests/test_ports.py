"""Which ports are in use, without knocking on closed ones."""

from __future__ import annotations

import socket

import pytest

from ultron import ports


@pytest.fixture(autouse=True)
def nothing_seen(monkeypatch):
    monkeypatch.setattr(ports, "_seen", (float("-inf"), None))


def test_a_listening_port_is_open_and_a_free_one_is_not():
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        assert ports.is_open(port)
        assert port in ports.listening()
    ports._seen = (float("-inf"), None)
    assert not ports.is_open(port)


def test_ten_questions_are_one_look(monkeypatch):
    looks = []
    monkeypatch.setattr(ports, "FRESH", 60)
    monkeypatch.setattr(ports, "listening", lambda: looks.append(1) or frozenset({80}))
    assert [p for p in range(78, 88) if ports.is_open(p)] == [80]
    assert looks == [1]


def test_it_knocks_when_the_system_does_not_tell(monkeypatch):
    monkeypatch.setattr(ports, "listening", lambda: None)
    with socket.create_server(("127.0.0.1", 0)) as server:
        assert ports.is_open(server.getsockname()[1])
