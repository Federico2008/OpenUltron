"""The keys file."""

from __future__ import annotations

import os

import pytest

from ultron import keys


@pytest.fixture
def file(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    return tmp_path / "cloud-keys.env"


def test_reads_names_and_values(file):
    file.write_text(
        "# commento\n\nA=1\n B = due=2 \nVUOTA=\n#C=3\nA=4\nQ=\"x y\"\nS='z'\nniente\n",
        encoding="utf-8-sig",  # Notepad may add a byte order mark
    )
    assert keys.read() == {"A": "4", "B": "due=2", "Q": "x y", "S": "z"}


def test_no_file_is_no_keys(file):
    assert keys.read() == {} and keys.load() is False


def test_get_prefers_the_environment_then_the_file(file, monkeypatch):
    monkeypatch.delenv("UNA_KEY", raising=False)
    assert keys.get("UNA_KEY") == ""
    file.write_text("UNA_KEY=file\n", encoding="utf-8")
    assert keys.get("UNA_KEY") == "file"
    monkeypatch.setenv("UNA_KEY", " ambiente ")
    assert keys.get("UNA_KEY") == "ambiente"


def test_load_puts_them_in_the_environment(file, monkeypatch):
    monkeypatch.setenv("UNA_KEY", "vecchia")
    file.write_text("UNA_KEY=nuova\n", encoding="utf-8")
    assert keys.load() is True and os.environ["UNA_KEY"] == "nuova"
