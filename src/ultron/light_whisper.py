"""Import faster-whisper without PyTorch.

CTranslate2, the engine under faster-whisper, does ``import torch, transformers`` at
import time if they are installed, only for its model *converters*. Ultron's voice extra
installs both (for Kokoro), so listening cost ~240 MB more in every process that did it.
Transcribing needs neither.
"""

from __future__ import annotations

import sys
import threading
from importlib.abc import MetaPathFinder
from types import ModuleType

_LOCK = threading.Lock()


class _Hide(MetaPathFinder):
    """Makes PyTorch look uninstalled, to the importing thread only."""

    names = {"torch", "transformers"}

    def __init__(self) -> None:
        self.owner = threading.get_ident()

    def find_spec(self, name, path=None, target=None):  # noqa: ANN001, ANN201
        if name in self.names and threading.get_ident() == self.owner:
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None


def load() -> ModuleType:
    """The ``faster_whisper`` module (ImportError if it isn't installed)."""
    with _LOCK:
        if "faster_whisper" in sys.modules:
            return sys.modules["faster_whisper"]
        hide = _Hide()
        sys.meta_path.insert(0, hide)
        try:
            import faster_whisper
        finally:
            sys.meta_path.remove(hide)
        return faster_whisper
