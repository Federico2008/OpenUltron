"""WhatsApp Baileys channel: extra_env is passed to the bridge process."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from ultron.channels.whatsapp_baileys import WhatsAppBaileysChannel


def _connect(channel: WhatsAppBaileysChannel) -> dict:
    fake = MagicMock()
    fake.stdout = iter(())
    fake.stderr = iter(())
    with (
        patch.object(
            WhatsAppBaileysChannel, "_ensure_bridge", return_value=Path("bridge.js")
        ),
        patch(
            "ultron.channels.whatsapp_baileys.subprocess.Popen", return_value=fake
        ) as popen,
        patch("ultron.channels.whatsapp_baileys.threading.Thread"),
    ):
        channel.connect()
    return popen.call_args.kwargs


def test_extra_env_is_merged_into_popen_env():
    kwargs = _connect(WhatsAppBaileysChannel(extra_env={"ULTRON_SELF_CHAT": "1"}))
    assert kwargs["env"]["ULTRON_SELF_CHAT"] == "1"
    assert "PATH" in kwargs["env"]


def test_without_extra_env_nothing_changes():
    kwargs = _connect(WhatsAppBaileysChannel())
    assert kwargs.get("env") is None
