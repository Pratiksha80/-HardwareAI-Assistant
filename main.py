"""Command-line entry point for the local hardware assistant."""
from __future__ import annotations

import os
import sys

from hwassist.assistant import HardwareAssistant
from hwassist.config import DEFAULT_MODEL
from hwassist.tui import run_tui


def _run_line_cli(assistant: HardwareAssistant) -> None:
    """Plain-text fallback for pipes and terminals without interactive TTYs."""
    print(f"Asama Local Hardware Assistant ({DEFAULT_MODEL})")
    print("Hardware facts are read locally. Type 'exit' or 'quit' to stop.\n")
    while True:
        try:
            question = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            break
        if question.lower() in {"exit", "quit"}:
            print("Goodbye.")
            break
        if question:
            try:
                print(f"Assistant: {assistant.reply(question)}\n")
            except Exception as exc:
                print(f"Assistant: Local processing failed: {exc}\n")


def main() -> None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        print("Do not run this hardware assistant as root.")
        return
    try:
        assistant = HardwareAssistant()
    except Exception as exc:
        print(f"Could not connect to local Ollama: {exc}")
        return
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        _run_line_cli(assistant)
        return
    try:
        run_tui(assistant)
    except Exception as exc:
        print(f"Could not start the terminal chat UI: {exc}")


if __name__ == "__main__":
    main()
