"""Small curses chat interface; uses only Python's standard library."""
from __future__ import annotations

import curses
import textwrap

from .assistant import HardwareAssistant
from .config import DEFAULT_MODEL


def _wrapped_messages(messages: list[tuple[str, str]], width: int) -> list[tuple[str, str]]:
    """Turn messages into role-tagged display lines at the current width."""
    width = max(12, width)
    lines: list[tuple[str, str]] = []
    for role, body in messages:
        label = "You  › " if role == "user" else "Assistant  › "
        continuation = " " * len(label)
        parts = body.splitlines() or [""]
        first = True
        for part in parts:
            wrapped = textwrap.wrap(part, max(1, width - len(label)), break_long_words=True, break_on_hyphens=False) or [""]
            for piece in wrapped:
                lines.append((role, (label if first else continuation) + piece))
                first = False
    return lines


def _safe_addstr(window, y: int, x: int, value: str, attr: int = 0) -> None:
    try:
        height, width = window.getmaxyx()
        if y < 0 or y >= height or x < 0 or x >= width:
            return
        window.addnstr(y, x, value, max(0, width - x - 1), attr)
    except curses.error:
        # A terminal resize can invalidate a drawing operation mid-frame.
        pass


class ChatTUI:
    def __init__(self, assistant: HardwareAssistant):
        self.assistant = assistant
        self.messages: list[tuple[str, str]] = [
            ("assistant", "Ask about CPU, RAM, storage, GPU, system details, or virtualization."),
        ]
        self.input = ""
        self.cursor = 0
        self.scroll = 0
        self.status = "Enter sends • PgUp/PgDn scroll • /help • /clear • /exit"
        self.input_history: list[str] = []
        self.history_index: int | None = None

    def draw(self, screen) -> None:
        screen.erase()
        height, width = screen.getmaxyx()
        if curses.has_colors():
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_CYAN, -1)
            curses.init_pair(2, curses.COLOR_GREEN, -1)
            curses.init_pair(3, curses.COLOR_YELLOW, -1)

        _safe_addstr(screen, 0, 1, "Asama  /  Local Hardware Assistant", curses.color_pair(1) | curses.A_BOLD if curses.has_colors() else curses.A_BOLD)
        _safe_addstr(screen, 1, 1, f"Model: {self.assistant.model if hasattr(self.assistant, 'model') else DEFAULT_MODEL}")
        if height < 7 or width < 32:
            _safe_addstr(screen, 3, 1, "Enlarge the terminal to use the chat view.", curses.A_BOLD)
            screen.refresh()
            return

        _safe_addstr(screen, 2, 0, "─" * (width - 1))
        input_top = height - 3
        transcript_top = 3
        transcript_height = input_top - transcript_top
        _safe_addstr(screen, input_top - 1, 0, "─" * (width - 1))

        rows = _wrapped_messages(self.messages, width - 3)
        max_scroll = max(0, len(rows) - transcript_height)
        self.scroll = min(max_scroll, max(0, self.scroll))
        start = max(0, len(rows) - transcript_height - self.scroll)
        visible = rows[start:start + transcript_height]
        for row, (role, value) in enumerate(visible, transcript_top):
            attr = curses.color_pair(2) if role == "user" and curses.has_colors() else 0
            _safe_addstr(screen, row, 1, value, attr)

        _safe_addstr(screen, input_top, 1, "> ", curses.color_pair(2) | curses.A_BOLD if curses.has_colors() else curses.A_BOLD)
        available = max(1, width - 5)
        left = max(0, min(self.cursor - available + 1, len(self.input) - available))
        visible_input = self.input[left:left + available]
        _safe_addstr(screen, input_top, 3, visible_input)
        cursor_x = min(width - 2, 3 + self.cursor - left)
        try:
            screen.move(input_top, max(3, cursor_x))
        except curses.error:
            pass
        status_attr = curses.color_pair(3) if curses.has_colors() else 0
        _safe_addstr(screen, height - 1, 1, self.status, status_attr)
        screen.refresh()

    def submit(self) -> bool:
        text = self.input.strip()
        self.input = ""
        self.cursor = 0
        self.history_index = None
        if not text:
            return True
        command = text.lower()
        if command in {"/exit", "/quit", "exit", "quit"}:
            return False
        if command == "/clear":
            self.messages = []
            self.assistant.session.clear()
            self.scroll = 0
            self.status = "Chat and local fact cache cleared."
            return True
        if command == "/help":
            self.messages.append(("user", text))
            self.messages.append(("assistant", "Ask a hardware question. Use /clear to reset the conversation or /exit to quit. Page Up and Page Down scroll the transcript."))
            self.status = "Help"
            return True

        self.input_history.append(text)
        self.messages.append(("user", text))
        self.status = "Reading local hardware and preparing an answer…"
        return True

    def answer_pending(self) -> None:
        if not self.messages or self.messages[-1][0] != "user":
            return
        question = self.messages[-1][1]
        try:
            answer = self.assistant.reply(question)
        except Exception as exc:
            answer = f"Local assistant error: {exc}"
        self.messages.append(("assistant", answer))
        self.status = "Enter sends • PgUp/PgDn scroll • /help • /clear • /exit"
        self.scroll = 0

    def run(self, screen) -> None:
        curses.curs_set(1)
        screen.keypad(True)
        screen.timeout(-1)
        while True:
            self.draw(screen)
            key = screen.get_wch()
            if key in ("\n", "\r", curses.KEY_ENTER):
                before = len(self.messages)
                if not self.submit():
                    break
                if len(self.messages) > before and self.messages[-1][0] == "user":
                    self.draw(screen)
                    self.answer_pending()
                self.scroll = 0
            elif key in (curses.KEY_BACKSPACE, "\b", "\x7f"):
                if self.cursor:
                    self.input = self.input[:self.cursor - 1] + self.input[self.cursor:]
                    self.cursor -= 1
            elif key == curses.KEY_DC:
                if self.cursor < len(self.input):
                    self.input = self.input[:self.cursor] + self.input[self.cursor + 1:]
            elif key == curses.KEY_LEFT:
                self.cursor = max(0, self.cursor - 1)
            elif key == curses.KEY_RIGHT:
                self.cursor = min(len(self.input), self.cursor + 1)
            elif key == curses.KEY_HOME:
                self.cursor = 0
            elif key == curses.KEY_END:
                self.cursor = len(self.input)
            elif key == curses.KEY_PPAGE:
                self.scroll += 5
            elif key == curses.KEY_NPAGE:
                self.scroll = max(0, self.scroll - 5)
            elif key == curses.KEY_UP:
                if self.input_history:
                    if self.history_index is None:
                        self.history_index = len(self.input_history) - 1
                    else:
                        self.history_index = max(0, self.history_index - 1)
                    self.input = self.input_history[self.history_index]
                    self.cursor = len(self.input)
            elif key == curses.KEY_DOWN:
                if self.history_index is not None:
                    self.history_index += 1
                    if self.history_index >= len(self.input_history):
                        self.history_index = None
                        self.input = ""
                    else:
                        self.input = self.input_history[self.history_index]
                    self.cursor = len(self.input)
            elif key in ("\x03",):
                break
            elif isinstance(key, str) and key.isprintable():
                self.input = self.input[:self.cursor] + key + self.input[self.cursor:]
                self.cursor += len(key)


def run_tui(assistant: HardwareAssistant) -> None:
    """Run the chat TUI until the user exits."""
    ui = ChatTUI(assistant)
    curses.wrapper(ui.run)

