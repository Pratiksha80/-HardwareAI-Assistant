"""Runtime configuration, driven by environment variables."""

from __future__ import annotations

import os

#: Default Ollama model. Small model that was pulled locally for this project.
DEFAULT_MODEL = os.environ.get("HWASSIST_MODEL", "llama3.2:1b")

#: How long a single local command or daemon call may take.
DEFAULT_TIMEOUT = float(os.environ.get("HWASSIST_TIMEOUT", "5"))

#: Maximum number of LLM/tool round-trips per user turn.
MAX_TOOL_STEPS = int(os.environ.get("HWASSIST_MAX_STEPS", "6"))


def ollama_base_url() -> str:
    """Return the Ollama base URL, tolerating a bare ``host:port``."""
    raw = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").strip()
    if not raw.startswith(("http://", "https://")):
        raw = "http://" + raw
    return raw.rstrip("/")


def socket_path() -> str:
    """Path of the privileged helper Unix domain socket."""
    return os.environ.get("HWASSIST_SOCKET", "/run/hwassist/hwassistd.sock")
