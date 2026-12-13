"""Conversation and hardware-fact state for multi-turn follow-ups."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field


@dataclass
class Session:
    """Holds chat history plus the hardware facts gathered so far."""

    history: list[dict] = field(default_factory=list)
    facts: dict[str, dict] = field(default_factory=dict)

    def add_user(self, text: str) -> None:
        self.history.append({"role": "user", "content": text})

    def add_assistant(self, text: str) -> None:
        self.history.append({"role": "assistant", "content": text})

    def record(self, tool: str, result: dict) -> None:
        """Cache a tool result so follow-up questions can reuse it."""
        self.facts[tool] = {"result": result, "ts": time.time()}

    def fact(self, tool: str) -> dict | None:
        entry = self.facts.get(tool)
        return entry["result"] if entry else None

    def facts_json(self) -> str:
        return json.dumps({name: entry["result"] for name, entry in self.facts.items()}, indent=2)

    def clear(self) -> None:
        self.history.clear()
        self.facts.clear()
