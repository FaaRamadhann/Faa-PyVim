#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Faa Ramadhan
"""
PyVim - a single-file, terminal-native mode-based text editor.

Requirements:
    python -m pip install prompt_toolkit pygments

Run:
    python pyvim.py [FILE ...]
    python pyvim.py --help
"""

from __future__ import annotations

import argparse
import asyncio
import contextvars
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

try:
    from prompt_toolkit import Application
    from prompt_toolkit.buffer import Buffer
    from prompt_toolkit.document import Document
    from prompt_toolkit.enums import EditingMode
    from prompt_toolkit.filters import Condition
    from prompt_toolkit.key_binding import KeyBindings, KeyPress
    from prompt_toolkit.keys import Keys
    from prompt_toolkit.layout import Layout
    from prompt_toolkit.layout.containers import HSplit, Window
    from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
    from prompt_toolkit.layout.margins import Margin, NumberedMargin
    from prompt_toolkit.layout.processors import TabsProcessor
    from prompt_toolkit.lexers import PygmentsLexer
    from prompt_toolkit.selection import SelectionState, SelectionType
    from prompt_toolkit.styles import Style
    from prompt_toolkit.widgets import TextArea
except ImportError:
    print(
        "PyVim requires prompt_toolkit.\n"
        "Install dependencies with: python -m pip install prompt_toolkit pygments",
        file=sys.stderr,
    )
    raise SystemExit(2)


APP_NAME = "PyVim"
VERSION = "0.4.1"

# A terminal that does not support bracketed paste delivers pasted text as a
# burst of ordinary key presses. Grouping a burst this large into one paste is
# safe: no human types this many keys between two reads, while pasting a block
# of code easily produces it. Smaller bursts stay untouched so fast normal-mode
# commands keep working.
PASTE_BURST_MIN_KEYS = 8

# Raw input is held for this many seconds so a paste split across several
# reads can be joined before keys are dispatched. Typing is much slower than
# this, so normal key presses still run as commands.
PASTE_BURST_SETTLE = 0.03


class PromptMargin(Margin):
    def __init__(self, get_prefix: Callable[[], str]) -> None:
        self._get_prefix = get_prefix

    def get_width(self, get_ui_content) -> int:
        prefix = self._get_prefix()
        return len(prefix) if prefix else 0

    def create_margin(self, window_render_info, width: int, height: int):
        prefix = self._get_prefix()
        if not prefix or width <= 0:
            return []
        return [("class:command.prompt", prefix[:width])]


@dataclass
class FileBuffer:
    path: Optional[Path]
    text_area: TextArea
    saved_text: str = ""
    name: str = "[No Name]"
    # True when an empty buffer should be written as a single newline
    # (for example a file that originally contained only "\n").
    final_newline: bool = False

    @property
    def modified(self) -> bool:
        return self.text_area.text != self.saved_text


class PyVim:
    def __init__(
        self,
        paths: list[str],
        *,
        clean: bool = False,
        autoindent: bool = True,
    ):
        self.mode = "NORMAL"
        self.message = f"PyVim {VERSION} — :help for commands"
        self.command_buffer = Buffer()
        self.search_pattern = ""
        self.search_forward = True
        self._search_reverse = False
        self.clean = clean

        self.buffers: list[FileBuffer] = []
        self.current_index = 0
        self.undo_stacks: dict[int, list[str]] = {}
        self.redo_stacks: dict[int, list[str]] = {}
        self._last_snapshot: dict[int, str] = {}

        self._visual_anchor: Optional[int] = None
        self._visual_kind = "char"
        self._replace_origin: list[tuple[int, Optional[str]]] = []
        self._register = ""
        self._register_linewise = False
        self._exit_requested = False
        # Auto-indent inserted by Enter: (row, indent). On the first text
        # insertion, if that text starts with whitespace (paste), the
        # inherited indent is removed so indentation does not stack.
        self._auto_indent_state: Optional[tuple[int, str]] = None

        # Raw input accumulates here for a very short moment so a paste that
        # arrives in several reads can be treated as one atomic paste.
        self._pending_input_keys: list[KeyPress] = []
        self._pending_flush_handle: Optional[asyncio.TimerHandle] = None

        # Pending normal-mode input (counts, operators such as "d"/"y"/"c",
        # and two-key commands such as "gg" and "r").
        self._count = ""
        self._pending: Optional[str] = None
        self._pending_count = 1
        self._pending_digits = ""

        # Editing options.
        self._tabstop = 4
        self._shiftwidth = 4
        self._expandtab = True
        self._autoindent = autoindent
        self._ignorecase = False
        self._wrap_lines = False

        self._show_line_numbers = True

        if not paths:
            paths = [""]

        for item in paths:
            self._add_buffer(item)

        self._build_ui()

    @property
    def editor(self) -> TextArea:
        return self.current.text_area

    @property
    def current(self) -> FileBuffer:
        return self.buffers[self.current_index]

    @property
    def register(self) -> str:
        return self._register

    @register.setter
    def register(self, value: str) -> None:
        self._register = value

    def _add_buffer(self, filename: str) -> None:
        path = Path(filename).expanduser() if filename else None
        text = ""
        name = str(path) if path is not None else "[No Name]"
        final_newline = False

        if path is not None:
            try:
                if path.exists():
                    if not path.is_file():
                        raise IsADirectoryError(f"{path} is a directory")
                    raw = (
                        path.read_text(encoding="utf-8", errors="replace")
                        .replace("\r\n", "\n")
                        .replace("\r", "\n")
                    )
                    ended_with_newline = raw.endswith("\n")
                    if ended_with_newline:
                        raw = raw[:-1]
                    text = raw
                    # A file containing only "\n" is an empty line and must
                    # keep that newline when it is written back.
                    final_newline = ended_with_newline and raw == ""
            except OSError as exc:
                raise SystemExit(f"PyVim: {exc}")

        area = TextArea(
            text=text,
            multiline=True,
            wrap_lines=False,
            line_numbers=True,
            scrollbar=True,
            read_only=True,
            focusable=True,
            search_field=None,
            lexer=self._make_lexer(path),
            style="class:editor",
        )

        entry = FileBuffer(path, area, text, name, final_newline)
        control = area.control
        if control.input_processors is None:
            control.input_processors = []
        control.input_processors.append(
            TabsProcessor(
                tabstop=lambda: self._tabstop,
                char1=" ",
                char2=" ",
            )
        )
        # Observe insertions so inherited auto-indent can be corrected when
        # the user pastes a line that already carries its own indentation.
        area.buffer.on_text_insert += self._handle_auto_indent_insert
        self.buffers.append(entry)

        key = id(entry)
        self.undo_stacks[key] = []
        self.redo_stacks[key] = []
        self._last_snapshot[key] = text

    @staticmethod
    def _make_lexer(path: Optional[Path]):
        if path is None:
            return None
        try:
            from pygments.lexers import get_lexer_for_filename

            lexer = get_lexer_for_filename(path.name)
            return PygmentsLexer(type(lexer))
        except Exception:
            return None

    def _prompt_prefix(self) -> str:
        if self.mode == "COMMAND":
            return ":"
        if self.mode == "SEARCH":
            return "?" if self._search_reverse else "/"
        return ""

    def _build_ui(self) -> None:
        self.status_control = FormattedTextControl(self._status_fragments)
        self.message_control = FormattedTextControl(
            lambda: [("class:message", self.message)]
        )

        self.status_window = Window(content=self.status_control, height=1)
        self.message_window = Window(content=self.message_control, height=1)
        self.command_window = Window(
            content=BufferControl(buffer=self.command_buffer),
            left_margins=[PromptMargin(self._prompt_prefix)],
            height=1,
            style="class:command",
            dont_extend_height=True,
        )

        self.kb = KeyBindings()
        self._register_bindings()

        self.editor_window = Window(
            content=self.current.text_area.control,
            left_margins=[NumberedMargin()] if self._show_line_numbers else [],
            style="class:editor",
            wrap_lines=Condition(lambda: self._wrap_lines),
        )

        body = HSplit([
            self.editor_window,
            self.status_window,
            self.message_window,
            self.command_window,
        ])
        self.layout = Layout(body, focused_element=self.editor_window)

        self.style = Style.from_dict({
            "editor": "bg:#101318 #d8dee9",
            "status": "bg:#3b4252 #eceff4",
            "status.mode": "bg:#88c0d0 #101318 bold",
            "status.modified": "#ebcb8b bold",
            "selected-text": "bg:#5e81ac #ffffff",
            "message": "bg:#20242c #a3be8c",
            "command": "bg:#20242c #eceff4",
            "command.prompt": "bg:#20242c #88c0d0 bold",
        })

        self.app = Application(
            layout=self.layout,
            key_bindings=self.kb,
            style=self.style,
            full_screen=True,
            mouse_support=True,
            editing_mode=EditingMode.EMACS,
        )
        self.app.ttimeoutlen = 0.05  # Esc langsung responsif
        self._set_mode("NORMAL")

    def _status_fragments(self):
        entry = self.current
        doc = entry.text_area.buffer.document
        row = doc.cursor_position_row + 1
        col = len(doc.current_line_before_cursor.expandtabs(self._tabstop)) + 1
        total = max(1, len(entry.text_area.text.split("\n")))
        modified = " [+]" if entry.modified else ""

        mode = self.mode
        if self._count:
            mode += f" {self._count}"
        if self._pending:
            mode += f" {self._pending}"
        if self._pending_digits:
            mode += self._pending_digits

        return [
            ("class:status.mode", f" {mode} "),
            ("class:status", f" {entry.name}{modified} "),
            ("class:status", "   "),
            ("class:status", f" {row}:{col}  {total} lines "),
        ]

    def _clear_all_selections(self) -> None:
        self._visual_anchor = None
        for entry in self.buffers:
            entry.text_area.buffer.selection_state = None

    def _set_mode(self, mode: str) -> None:
        previous_mode = self.mode
        self.mode = mode

        # Any half-typed normal-mode command is aborted by a mode change.
        self._count = ""
        self._pending = None
        self._pending_count = 1
        self._pending_digits = ""

        # Track the characters that Replace mode overwrote in this editing
        # session, so Backspace can restore them instead of leaving gaps.
        if mode == "REPLACE" and previous_mode != "REPLACE":
            self._replace_origin.clear()
        elif mode != "REPLACE":
            self._replace_origin.clear()

        for i, entry in enumerate(self.buffers):
            entry.text_area.read_only = not (
                i == self.current_index and mode in ("INSERT", "REPLACE")
            )

        if mode not in ("VISUAL", "VISUAL LINE"):
            self._clear_all_selections()

        if mode in ("COMMAND", "SEARCH"):
            self.layout.focus(self.command_window)
        else:
            self.layout.focus(self.editor_window)

        self.app.invalidate()

    def _set_buffer_text(
        self,
        buf: Buffer,
        text: str,
        cursor_position: int,
    ) -> None:
        pos = max(0, min(cursor_position, len(text)))
        buf.set_document(
            Document(text=text, cursor_position=pos),
            bypass_readonly=True,
        )

    def _snapshot(self) -> None:
        key = id(self.current)
        now = self.current.text_area.text
        previous = self._last_snapshot.get(key, now)

        if now != previous:
            stack = self.undo_stacks[key]
            stack.append(previous)
            if len(stack) > 500:
                del stack[0]
            self.redo_stacks[key].clear()
            self._last_snapshot[key] = now

    def _replace_text(self, value: str, *, record_undo: bool = False) -> None:
        entry = self.current
        key = id(entry)
        area = entry.text_area
        old = area.text

        if record_undo and old != value:
            stack = self.undo_stacks[key]
            stack.append(old)
            if len(stack) > 500:
                del stack[0]
            self.redo_stacks[key].clear()

        self._set_buffer_text(area.buffer, value, area.buffer.cursor_position)
        self._last_snapshot[key] = value

    def _replace_char_at_cursor(self, ch: str) -> None:
        buf = self.current.text_area.buffer
        pos = buf.cursor_position
        text = buf.text
        original = text[pos] if pos < len(text) and text[pos] != "\n" else None

        self._replace_origin.append((pos, original))
        if len(self._replace_origin) > 500:
            del self._replace_origin[0]

        # Buffer.insert_text() already implements Vim-like Replace semantics:
        # it overwrites characters but inserts instead of overwriting a
        # newline.  It also updates the document atomically, which is much
        # faster than rebuilding the whole buffer for every typed character.
        buf.insert_text(ch, overwrite=True)

    def _replace_backspace(self) -> None:
        buf = self.current.text_area.buffer

        if self._replace_origin:
            pos, original = self._replace_origin.pop()
            pos = max(0, min(pos, len(buf.text)))
            buf.cursor_position = pos

            if original is None:
                if pos < len(buf.text):
                    buf.delete(1)
            else:
                text = buf.text
                self._set_buffer_text(
                    buf,
                    text[:pos] + original + text[pos + 1:],
                    pos,
                )
        else:
            buf.delete_before_cursor()

        self.app.invalidate()

    def _replace_delete(self) -> None:
        buf = self.current.text_area.buffer
        buf.delete(1)
        self._replace_origin.clear()
        self.app.invalidate()

    def _replace_insert_text(self, data: str) -> None:
        """Paste text in Replace mode, overwriting one line at a time."""
        buf = self.current.text_area.buffer
        lines = data.split("\n")

        for index, line in enumerate(lines):
            if line:
                buf.insert_text(line, overwrite=True)
            if index < len(lines) - 1:
                buf.insert_text("\n")

        self._replace_origin.clear()

    # ------------------------------------------------------------------
    # Indentation, tab stops and text-range helpers
    # ------------------------------------------------------------------
    def _line_count(self, text: str) -> int:
        return text.count("\n") + 1

    def _line_start_index(self, text: str, row: int) -> int:
        if row <= 0:
            return 0
        position = 0
        for _ in range(row):
            newline = text.find("\n", position)
            if newline < 0:
                return len(text)
            position = newline + 1
        return position

    def _row_bounds(self, text: str, row: int) -> tuple[int, int]:
        start = self._line_start_index(text, row)
        newline = text.find("\n", start)
        end = len(text) if newline < 0 else newline
        return start, end

    def _goto_row(self, row: int, *, first_nonblank: bool = False) -> None:
        buf = self.current.text_area.buffer
        text = buf.text
        row = max(0, min(row, self._line_count(text) - 1))
        start, end = self._row_bounds(text, row)
        if first_nonblank:
            line = text[start:end]
            start += len(line) - len(line.lstrip())
        buf.cursor_position = start
        self.app.invalidate()

    def _indent_unit(self) -> str:
        return "\t" if not self._expandtab else " " * self._shiftwidth

    def _display_col_of_cursor(self) -> int:
        doc = self.current.text_area.buffer.document
        return len(doc.current_line_before_cursor.expandtabs(self._tabstop))

    def _insert_tab(self, *, replace: bool = False) -> None:
        chunk = (
            " " * (self._tabstop - (self._display_col_of_cursor() % self._tabstop))
            if self._expandtab
            else "\t"
        )
        buf = self.current.text_area.buffer
        if replace:
            for char in chunk:
                self._replace_char_at_cursor(char)
        else:
            buf.insert_text(chunk)
        # Do not snapshot here: Insert mode is committed as one undo step
        # when it ends, so Tab/Enter do not split an editing session.
        self.app.invalidate()

    def _insert_newline(self) -> None:
        buf = self.current.text_area.buffer
        # Drop any pending correction from the previous line first.
        self._auto_indent_state = None
        indent = ""
        if self._autoindent:
            line = buf.document.current_line
            match = re.match(r"[ \t]*", line)
            if match:
                indent = match.group(0)
        buf.insert_text("\n" + indent)
        if self.mode == "INSERT" and indent:
            row = buf.document.cursor_position_row
            self._auto_indent_state = (row, indent)
        self.app.invalidate()

    def _handle_auto_indent_insert(self, buf: Buffer) -> None:
        """Remove Enter's inherited indent if typed/pasted text has its own.

        This callback is the fallback for terminals that deliver input as
        ordinary key events instead of a single BracketedPaste event. The
        bracketed-paste path handles the same adjustment atomically in
        ``_prepare_paste`` below.
        """
        state = self._auto_indent_state
        if state is None:
            return
        if self.mode != "INSERT" or buf is not self.current.text_area.buffer:
            self._auto_indent_state = None
            return

        row, inherited = state
        self._auto_indent_state = None
        if not inherited:
            return

        lines = buf.text.split("\n")
        if not 0 <= row < len(lines):
            return

        line = lines[row]
        if not line.startswith(inherited):
            return

        # Only remove the indent inserted by Enter. Keep the whitespace
        # supplied by the user's input (or dedent a closing bracket).
        supplied = line[len(inherited):]
        if not supplied or not self._should_drop_inherited_indent(supplied):
            return

        lines[row] = supplied
        self._set_buffer_text(
            buf,
            "\n".join(lines),
            max(0, buf.cursor_position - len(inherited)),
        )

    @staticmethod
    def _should_drop_inherited_indent(text: str) -> bool:
        """True when incoming text carries (or removes) its own indentation.

        Leading whitespace means the pasted line is already indented, while a
        closing bracket at the start of the line belongs at the outer level.
        """
        if not text:
            return False
        return text[0].isspace() or text[0] in "}])"

    def _prepare_paste(self, buf: Buffer, data: str) -> str:
        """Normalize a paste and cancel only the pending Enter indentation.

        Bracketed paste arrives as one atomic payload. Adjusting the pending
        indentation before insertion avoids the text-insert callback changing
        the buffer while the paste itself is being applied.
        """
        data = data.replace("\r\n", "\n").replace("\r", "\n")
        state = self._auto_indent_state
        self._auto_indent_state = None

        if (
            self.mode == "INSERT"
            and buf is self.current.text_area.buffer
            and state is not None
            and data
        ):
            row, inherited = state
            if inherited and self._should_drop_inherited_indent(data):
                lines = buf.text.split("\n")
                if 0 <= row < len(lines) and lines[row].startswith(inherited):
                    lines[row] = lines[row][len(inherited):]
                    cursor = max(0, buf.cursor_position - len(inherited))
                    self._set_buffer_text(buf, "\n".join(lines), cursor)

        return data

    @staticmethod
    def _key_is_paste_text(key_press: KeyPress) -> bool:
        key = key_press.key
        if key in (Keys.ControlM, Keys.ControlJ, Keys.ControlI):
            return True
        return isinstance(key, str) and len(key) == 1 and key.isprintable()

    def _coalesce_paste_burst(self, keys: list[KeyPress]) -> list[KeyPress]:
        """Turn a raw key burst into one BracketedPaste event.

        Some terminals (notably pasting through ``adb shell`` into a chroot)
        do not send bracketed-paste markers, so prompt_toolkit parses the
        pasted block as individual key presses. In Normal mode the first
        character would then be executed as a command, and in Insert mode
        every newline would trigger auto-indent. Collapsing such a burst into
        a paste event keeps the text intact.
        """
        if not keys:
            return keys
        if any(key_press.key == Keys.BracketedPaste for key_press in keys):
            return keys

        result: list[KeyPress] = []
        run: list[KeyPress] = []

        def flush_run() -> None:
            if (
                len(run) >= PASTE_BURST_MIN_KEYS
                and not self._is_key_repeat(run)
            ):
                text = "".join(key_press.data for key_press in run)
                result.append(KeyPress(Keys.BracketedPaste, data=text))
            else:
                result.extend(run)
            run.clear()

        for key_press in keys:
            if self._key_is_paste_text(key_press):
                run.append(key_press)
            else:
                flush_run()
                result.append(key_press)
        flush_run()
        return result

    @staticmethod
    def _is_key_repeat(run: list[KeyPress]) -> bool:
        """A held key emits the same character over and over (no newline)."""
        if any(
            key_press.key in (Keys.ControlM, Keys.ControlJ)
            for key_press in run
        ):
            return False
        return len({key_press.data for key_press in run}) == 1

    def _install_paste_burst_detection(self) -> None:
        """Debounce raw input and turn long bursts into one paste event."""
        input_obj = self.app.input
        if input_obj is None or getattr(input_obj, "_pyvim_paste_wrapped", False):
            return

        original_read_keys = input_obj.read_keys
        original_flush_keys = getattr(input_obj, "flush_keys", None)

        def read_keys() -> list[KeyPress]:
            keys = original_read_keys()
            if not keys:
                return keys
            self._pending_input_keys.extend(keys)
            self._schedule_pending_input_flush()
            return []

        try:
            input_obj.read_keys = read_keys
            if original_flush_keys is not None:
                def flush_keys() -> list[KeyPress]:
                    keys = self._take_pending_input_keys()
                    keys.extend(original_flush_keys())
                    if not keys:
                        return keys
                    return self._coalesce_paste_burst(keys)

                input_obj.flush_keys = flush_keys
            input_obj._pyvim_paste_wrapped = True
        except (AttributeError, TypeError):
            # Some input implementations may forbid instance attributes; in
            # that case the per-key auto-indent fallback still applies.
            pass

    def _schedule_pending_input_flush(self) -> None:
        if self._pending_flush_handle is not None:
            self._pending_flush_handle.cancel()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        context = contextvars.copy_context()
        self._pending_flush_handle = loop.call_later(
            PASTE_BURST_SETTLE,
            context.run,
            self._flush_pending_input,
        )

    def _take_pending_input_keys(self) -> list[KeyPress]:
        if self._pending_flush_handle is not None:
            self._pending_flush_handle.cancel()
            self._pending_flush_handle = None
        keys = self._pending_input_keys
        self._pending_input_keys = []
        return keys

    def _flush_pending_input(self) -> None:
        self._pending_flush_handle = None
        keys = self._pending_input_keys
        self._pending_input_keys = []
        if not keys or not self.app.is_running:
            return
        keys = self._coalesce_paste_burst(keys)
        processor = self.app.key_processor
        processor.feed_multiple(keys)
        processor.process_keys()

    def _open_line(self, *, above: bool) -> None:
        buf = self.current.text_area.buffer
        text = buf.text
        doc = buf.document
        line_start = doc.translate_row_col_to_index(doc.cursor_position_row, 0)
        line_end = doc.translate_row_col_to_index(
            doc.cursor_position_row, len(doc.current_line)
        )

        indent = ""
        if self._autoindent:
            match = re.match(r"[ \t]*", doc.current_line)
            if match:
                indent = match.group(0)

        if above:
            new_text = text[:line_start] + indent + "\n" + text[line_start:]
            cursor = line_start + len(indent)
        else:
            new_text = text[:line_end] + "\n" + indent + text[line_end:]
            cursor = line_end + 1 + len(indent)

        self._set_buffer_text(buf, new_text, min(cursor, len(new_text)))
        self._set_mode("INSERT")

    def _outdent_current_line(self, *, replace: bool = False) -> None:
        row = self.current.text_area.buffer.document.cursor_position_row
        if replace:
            self._replace_origin.clear()
        self._indent_lines(row, row, outdent=True, snapshot=False)
        self.app.invalidate()

    def _indent_lines(
        self,
        first_row: int,
        last_row: int,
        *,
        outdent: bool = False,
        snapshot: bool = True,
    ) -> None:
        buf = self.current.text_area.buffer
        text = buf.text
        lines = text.split("\n")
        first_row = max(0, min(first_row, len(lines) - 1))
        last_row = max(first_row, min(last_row, len(lines) - 1))

        doc = buf.document
        cursor_row = doc.cursor_position_row
        cursor_col = doc.cursor_position_col
        unit = self._indent_unit()

        for row in range(first_row, last_row + 1):
            line = lines[row]
            if outdent:
                if line.startswith("\t"):
                    removed = 1
                else:
                    removed = min(
                        len(line) - len(line.lstrip(" ")),
                        self._shiftwidth,
                    )
                lines[row] = line[removed:]
                if row == cursor_row:
                    cursor_col = max(0, cursor_col - removed)
            else:
                lines[row] = unit + line
                if row == cursor_row:
                    cursor_col += len(unit)

        new_text = "\n".join(lines)
        new_position = self._line_start_index(new_text, cursor_row) + cursor_col
        self._set_buffer_text(buf, new_text, min(new_position, len(new_text)))
        if snapshot:
            self._snapshot()

    def _linewise_range(self, first_row: int, last_row: int) -> tuple[int, int]:
        text = self.current.text_area.text
        total = self._line_count(text)
        first_row = max(0, min(first_row, total - 1))
        last_row = max(0, min(last_row, total - 1))
        if last_row < first_row:
            first_row, last_row = last_row, first_row
        start = self._line_start_index(text, first_row)
        _, last_end = self._row_bounds(text, last_row)
        end = last_end if last_row >= total - 1 else last_end + 1
        return start, end

    def _operator_motion_range(
        self, key: str, count: int
    ) -> Optional[tuple[int, int, bool]]:
        area = self.current.text_area
        buf = area.buffer
        doc = buf.document
        text = area.text
        position = buf.cursor_position
        total = self._line_count(text)
        row = doc.cursor_position_row
        line_start = doc.translate_row_col_to_index(row, 0)
        line_end = doc.translate_row_col_to_index(row, len(doc.current_line))

        if key in ("j", "KEY_DOWN"):
            return (*self._linewise_range(row, min(total - 1, row + count)), True)
        if key in ("k", "KEY_UP"):
            return (*self._linewise_range(max(0, row - count), row), True)
        if key == "G":
            target_row = (
                total - 1 if count == 1 else min(total - 1, count - 1)
            )
            return (*self._linewise_range(row, target_row), True)
        if key in ("h", "KEY_LEFT"):
            return (max(line_start, position - count), position, False)
        if key in ("l", "KEY_RIGHT"):
            return (position, min(line_end, position + count), False)
        if key in ("0", "KEY_HOME"):
            return (line_start, position, False)
        if key == "^":
            line = doc.current_line
            target = line_start + (len(line) - len(line.lstrip()))
            target = min(target, line_end)
            return (min(target, position), max(target, position), False)
        if key in ("$", "KEY_END"):
            return (position, line_end, False)
        if key == "w":
            offset = doc.find_next_word_beginning(count=count)
            target = position + offset if offset is not None else line_end
            return (position, max(position, target), False)
        if key == "b":
            offset = doc.find_previous_word_beginning(count=count)
            target = position + offset if offset is not None else 0
            return (min(position, target), position, False)
        if key == "e":
            offset = doc.find_next_word_ending(count=count)
            if offset is None:
                target = line_end
            else:
                # find_next_word_ending() returns the position just after
                # the final character of the word.
                target = min(len(text), position + offset)
            if target <= position:
                return None
            return (position, target, False)
        return None

    def _apply_operator(
        self,
        operator: str,
        start: int,
        end: int,
        linewise: bool,
    ) -> None:
        area = self.current.text_area
        buf = area.buffer
        text = area.text
        if end < start:
            start, end = end, start
        selected = text[start:end]

        if linewise:
            register_value = selected or "\n"
            if not register_value.endswith("\n"):
                register_value += "\n"
        else:
            register_value = selected

        if operator in ("d", "y", "c") and (selected or linewise):
            self.register = register_value
            self._register_linewise = linewise

        if operator == "y":
            # Yanking must not move the cursor (Vim keeps it in place).
            self.message = f"Yanked {len(selected)} character(s)"
            self.app.invalidate()
            return

        if operator in (">", "<"):
            first_row = text.count("\n", 0, start)
            last_row = (
                text.count("\n", 0, max(start, end - 1))
                if end > start
                else first_row
            )
            self._indent_lines(first_row, last_row, outdent=(operator == "<"))
            self.message = "Indented" if operator == ">" else "Outdented"
            return

        if operator == "c" and linewise:
            lines = text.split("\n")
            first_row = text.count("\n", 0, start)
            last_row = (
                text.count("\n", 0, max(start, end - 1))
                if end > start
                else first_row
            )
            lines[first_row:last_row + 1] = [""]
            new_text = "\n".join(lines)
            self._set_buffer_text(
                buf,
                new_text,
                self._line_start_index(new_text, first_row),
            )
            # Keep the change and the text typed in Insert mode in one
            # undo step; Esc commits the session.
            self._set_mode("INSERT")
            self.message = "-- INSERT --"
            return

        delete_start = start
        if (
            linewise
            and end >= len(text)
            and start > 0
            and text[start - 1] == "\n"
        ):
            delete_start = start - 1

        new_text = text[:delete_start] + text[end:]
        cursor = min(delete_start, len(new_text))
        self._set_buffer_text(buf, new_text, cursor)

        if operator == "c":
            # The deletion is part of the Insert session that follows, so
            # it is committed on Esc together with the typed text.
            self._set_mode("INSERT")
            self.message = "-- INSERT --"
        else:
            self._snapshot()
            self.message = f"Deleted {len(selected)} character(s)"

    def _delete_forward(
        self,
        count: int = 1,
        *,
        snapshot: bool = True,
        clamp: bool = True,
    ) -> None:
        buf = self.current.text_area.buffer
        text = buf.text
        position = buf.cursor_position
        if position >= len(text):
            return
        if text[position] == "\n":
            # There is no character under the cursor on an empty line.
            return
        doc = buf.document
        line_end = doc.translate_row_col_to_index(
            doc.cursor_position_row, len(doc.current_line)
        )
        end = min(line_end, position + count)
        self.register = text[position:end]
        self._register_linewise = False
        new_text = text[:position] + text[end:]
        cursor = min(position, len(new_text))
        self._set_buffer_text(buf, new_text, cursor)
        if clamp and cursor > 0:
            # Deleting the last character(s) leaves the cursor on the
            # newline; Vim keeps it on the last remaining character.
            if cursor >= len(new_text) or new_text[cursor] == "\n":
                line_start = new_text.rfind("\n", 0, cursor) + 1
                buf.cursor_position = max(line_start, cursor - 1)
        if snapshot:
            self._snapshot()

    def _delete_backward(self, count: int = 1) -> None:
        buf = self.current.text_area.buffer
        text = buf.text
        position = buf.cursor_position
        doc = buf.document
        line_start = doc.translate_row_col_to_index(
            doc.cursor_position_row, 0
        )
        start = max(line_start, position - count)
        if start == position:
            return
        self.register = text[start:position]
        self._register_linewise = False
        new_text = text[:start] + text[position:]
        self._set_buffer_text(buf, new_text, min(start, len(new_text)))
        self._snapshot()

    def _join_lines(self, count: int = 1) -> None:
        buf = self.current.text_area.buffer
        text = buf.text
        lines = text.split("\n")
        row = buf.document.cursor_position_row
        if row >= len(lines) - 1:
            self.message = "Nothing to join"
            return
        span = count if count > 1 else 2
        end_row = min(len(lines) - 1, row + span - 1)
        join_point = len(lines[row])
        joined = lines[row]
        for next_row in range(row + 1, end_row + 1):
            piece = lines[next_row].lstrip()
            if joined and piece:
                joined += " " + piece
            else:
                joined += piece
        lines[row:end_row + 1] = [joined]
        new_text = "\n".join(lines)
        position = self._line_start_index(new_text, row) + join_point
        self._set_buffer_text(buf, new_text, min(position, len(new_text)))
        self._snapshot()
        self.message = f"Joined {end_row - row + 1} lines"

    def _toggle_case(self, count: int = 1) -> None:
        buf = self.current.text_area.buffer
        text = buf.text
        position = buf.cursor_position
        doc = buf.document
        line_start = doc.translate_row_col_to_index(
            doc.cursor_position_row, 0
        )
        line_end = doc.translate_row_col_to_index(
            doc.cursor_position_row, len(doc.current_line)
        )
        end = min(line_end, position + count)
        if end <= position:
            return
        chars = list(text)
        for index in range(position, end):
            char = chars[index]
            chars[index] = (
                char.lower() if char.isupper()
                else char.upper() if char.islower()
                else char
            )
        new_text = "".join(chars)
        cursor = end if end < line_end else max(line_start, line_end - 1)
        self._set_buffer_text(buf, new_text, min(cursor, len(new_text)))
        self._snapshot()

    def _replace_chars(self, char: str, count: int = 1) -> None:
        buf = self.current.text_area.buffer
        text = buf.text
        position = buf.cursor_position
        doc = buf.document
        line_end = doc.translate_row_col_to_index(
            doc.cursor_position_row, len(doc.current_line)
        )
        end = min(line_end, position + count)
        if end <= position:
            return
        new_text = text[:position] + char * (end - position) + text[end:]
        cursor = min(end - 1, len(new_text))
        self._set_buffer_text(buf, new_text, max(0, cursor))
        self._snapshot()
        self.message = f"Replaced {end - position} character(s)"

    def _replace_chars_with_newline(self, count: int = 1) -> None:
        """Vim's ``r<CR>``: replace characters with a line break."""
        buf = self.current.text_area.buffer
        text = buf.text
        position = buf.cursor_position
        if position >= len(text) or text[position] == "\n":
            return
        doc = buf.document
        line_end = doc.translate_row_col_to_index(
            doc.cursor_position_row, len(doc.current_line)
        )
        end = min(line_end, position + count)
        if end <= position:
            return
        new_text = text[:position] + ("\n" * (end - position)) + text[end:]
        # The cursor lands at column 0 of the first newly created line.
        self._set_buffer_text(buf, new_text, min(position + 1, len(new_text)))
        self._snapshot()
        self.message = "Replaced with line break"

    def _word_under_cursor(self) -> str:
        doc = self.current.text_area.buffer.document
        line = doc.current_line
        column = min(doc.cursor_position_col, len(line))
        if not line:
            return ""
        start = column
        while start > 0 and (
            line[start - 1].isalnum() or line[start - 1] == "_"
        ):
            start -= 1
        end = column
        while end < len(line) and (
            line[end].isalnum() or line[end] == "_"
        ):
            end += 1
        return line[start:end]

    def _update_visual_selection(self) -> None:
        if self._visual_anchor is None or self.mode not in ("VISUAL", "VISUAL LINE"):
            return

        selection_type = (
            SelectionType.LINES
            if self._visual_kind == "line"
            else SelectionType.CHARACTERS
        )
        self.current.text_area.buffer.selection_state = SelectionState(
            self._visual_anchor,
            selection_type,
        )
        self.app.invalidate()

    def _visual_range(self) -> tuple[int, int]:
        buf = self.current.text_area.buffer
        text = buf.text

        if not text:
            return 0, 0

        anchor = self._visual_anchor
        if anchor is None:
            anchor = buf.cursor_position

        # Positions at len(text) are valid: they represent the empty last
        # line, which the linewise selection code below handles.
        anchor = max(0, min(anchor, len(text)))
        cursor = max(0, min(buf.cursor_position, len(text)))

        if self._visual_kind == "line":
            low = min(anchor, cursor)
            high = max(anchor, cursor)
            start = text.rfind("\n", 0, low) + 1
            newline = text.find("\n", high)
            end = len(text) if newline < 0 else newline + 1
            return start, end

        start = min(anchor, cursor)
        end = min(len(text), max(anchor, cursor) + 1)
        return start, end

    def _copy_selection(
        self,
        *,
        delete: bool = False,
        change: bool = False,
    ) -> None:
        buf = self.current.text_area.buffer
        start, end = self._visual_range()
        selected = buf.text[start:end]
        linewise = self._visual_kind == "line"

        if not selected and not linewise:
            self.message = "Nothing selected"
            self._set_mode("NORMAL")
            return

        if linewise:
            register_value = selected if selected else "\n"
            if not register_value.endswith("\n"):
                register_value += "\n"
        else:
            register_value = selected

        self.register = register_value
        self._register_linewise = linewise

        clipboard_message = ""
        try:
            import pyperclip

            pyperclip.copy(selected)
            clipboard_message = " + system clipboard"
        except Exception:
            pass

        if delete:
            old_text = buf.text
            delete_start = start
            # Deleting the last (linewise) line must also remove the newline
            # that precedes it, otherwise an empty trailing line is left.
            if (
                self._visual_kind == "line"
                and end >= len(old_text)
                and start > 0
                and old_text[start - 1] == "\n"
            ):
                delete_start = start - 1
            new_text = old_text[:delete_start] + old_text[end:]
            self._set_buffer_text(
                buf, new_text, min(delete_start, len(new_text))
            )
            if not change:
                self._snapshot()

        self._visual_anchor = None
        self._set_mode("INSERT" if change else "NORMAL")
        action = "Deleted" if delete else "Copied"
        self.message = (
            f"{action} {len(selected)} character(s){clipboard_message}"
        )

    def _paste_register(self, *, after: bool = True) -> None:
        buf = self.current.text_area.buffer
        text = buf.text
        pos = buf.cursor_position

        if not self.register:
            return

        if not self._register_linewise:
            insert_at = (
                min(len(text), pos + 1)
                if after and pos < len(text) and text[pos] != "\n"
                else pos
            )
            value = self.register
            new_text = text[:insert_at] + value + text[insert_at:]
            cursor = insert_at + len(value) - 1 if value else insert_at
        else:
            line_start = text.rfind("\n", 0, pos) + 1
            line_end_index = text.find("\n", pos)
            line_end = (
                len(text)
                if line_end_index < 0
                else line_end_index + 1
            )

            value = self.register
            if not value.endswith("\n"):
                value += "\n"

            if after:
                insert_at = line_end
                if insert_at == len(text):
                    # Appending after the last line always starts a new line.
                    # The register's trailing newline is a terminator, not an
                    # extra blank line.
                    prefix = "\n" if text else ""
                    block = value[:-1] if value.endswith("\n") else value
                    value = prefix + block
                    cursor = insert_at + len(prefix)
                else:
                    cursor = insert_at
            else:
                insert_at = line_start
                cursor = line_start

            new_text = text[:insert_at] + value + text[insert_at:]

        self._set_buffer_text(buf, new_text, cursor)
        self._snapshot()

    def _move_cursor_key(self, key: str, *, insert: bool = False) -> None:
        buf = self.current.text_area.buffer
        doc = buf.document
        row = doc.cursor_position_row
        line_start = doc.translate_row_col_to_index(row, 0)
        line_end = doc.translate_row_col_to_index(row, len(doc.current_line))

        if key in ("h", "KEY_LEFT"):
            if buf.cursor_position > line_start:
                buf.cursor_position = buf.cursor_position - 1
        elif key in ("l", "KEY_RIGHT"):
            # In Insert/Replace mode the cursor may sit just past the last
            # character so text can be appended there.
            limit = line_end if insert else max(line_start, line_end - 1)
            if buf.cursor_position < limit:
                buf.cursor_position = buf.cursor_position + 1
        elif key in ("j", "KEY_DOWN"):
            buf.cursor_down()
        elif key in ("k", "KEY_UP"):
            buf.cursor_up()
        elif key in ("0", "KEY_HOME"):
            buf.cursor_position = line_start
        elif key in ("$", "KEY_END"):
            # Vim puts the cursor on the last character of the line. Using
            # line_end would place it on the newline, where "x" would join
            # lines instead of deleting the last character.
            if insert:
                buf.cursor_position = line_end
            else:
                buf.cursor_position = (
                    max(line_start, line_end - 1) if line_end > line_start
                    else line_start
                )
        elif key == "^":
            line = doc.current_line
            buf.cursor_position = line_start + (
                len(line) - len(line.lstrip())
            )
        elif key == "w":
            offset = doc.find_next_word_beginning()
            if offset is not None:
                buf.cursor_position = buf.cursor_position + offset
        elif key == "b":
            offset = doc.find_previous_word_beginning()
            if offset is not None:
                buf.cursor_position = buf.cursor_position + offset
        elif key == "e":
            offset = doc.find_next_word_ending()
            if offset is not None and offset > 0:
                buf.cursor_position = min(
                    len(buf.text) - 1,
                    buf.cursor_position + offset - 1,
                )
        elif key == "G":
            last_row = max(0, doc.line_count - 1)
            buf.cursor_position = doc.translate_row_col_to_index(last_row, 0)

    def _visual(self, key: str) -> None:
        if key.isdigit() and (self._count or key != "0"):
            self._count += key
            self.message = f"Count: {self._count}"
            self.app.invalidate()
            return
        count = int(self._count) if self._count else 1
        self._count = ""

        if self._pending == "g":
            self._pending = None
            if key == "g":
                self._goto_row(0, first_nonblank=True)
                self._update_visual_selection()
            else:
                self.message = "gg cancelled"
            return

        if key == "g":
            self._pending = "g"
            self.message = "g..."
            self.app.invalidate()
            return

        if key == "y":
            self._copy_selection()
            return
        if key in ("d", "x"):
            self._copy_selection(delete=True)
            return
        if key == "c":
            if self._visual_kind == "line":
                start, end = self._visual_range()
                self._visual_anchor = None
                self._apply_operator("c", start, end, True)
                self.message = "-- INSERT --"
            else:
                self._copy_selection(delete=True, change=True)
            return
        if key == "v":
            self._visual_kind = (
                "line" if self._visual_kind == "char" else "char"
            )
            self.mode = (
                "VISUAL LINE"
                if self._visual_kind == "line"
                else "VISUAL"
            )
            self._update_visual_selection()
            return
        if key == "o":
            if self._visual_anchor is not None:
                buf = self.current.text_area.buffer
                current = buf.cursor_position
                buf.cursor_position = self._visual_anchor
                self._visual_anchor = current
                self._update_visual_selection()
            return
        if key in (">", "<"):
            buf = self.current.text_area.buffer
            text = buf.text
            start, end = self._visual_range()
            first_row = text.count("\n", 0, start)
            last_row = (
                text.count("\n", 0, max(start, end - 1))
                if end > start
                else first_row
            )
            self._indent_lines(first_row, last_row, outdent=(key == "<"))
            self._visual_anchor = None
            self._set_mode("NORMAL")
            self.message = "Indented" if key == ">" else "Outdented"
            return
        if key == "~":
            buf = self.current.text_area.buffer
            text = buf.text
            start, end = self._visual_range()
            selected = text[start:end]
            flipped = "".join(
                char.lower() if char.isupper()
                else char.upper() if char.islower()
                else char
                for char in selected
            )
            new_text = text[:start] + flipped + text[end:]
            self._set_buffer_text(buf, new_text, start)
            self._snapshot()
            self._visual_anchor = None
            self._set_mode("NORMAL")
            self.message = f"Toggled {len(selected)} character(s)"
            return
        if key == "J":
            buf = self.current.text_area.buffer
            text = buf.text
            start, end = self._visual_range()
            first_row = text.count("\n", 0, start)
            last_row = (
                text.count("\n", 0, max(start, end - 1))
                if end > start
                else first_row
            )
            buf.cursor_position = self._line_start_index(text, first_row)
            self._join_lines(last_row - first_row + 1)
            self._visual_anchor = None
            self._set_mode("NORMAL")
            return
        if key in ("p", "P"):
            if not self.register:
                self.message = "Register is empty"
                return
            buf = self.current.text_area.buffer
            text = buf.text
            start, end = self._visual_range()
            value = self.register
            new_text = text[:start] + value + text[end:]
            cursor = start + max(0, len(value) - 1)
            self._set_buffer_text(
                buf, new_text, min(cursor, len(new_text))
            )
            self._snapshot()
            self._visual_anchor = None
            self._set_mode("NORMAL")
            self.message = f"Pasted {len(value)} character(s)"
            return

        self._move_cursor_key(key)
        for _ in range(max(1, count) - 1):
            self._move_cursor_key(key)
        self._update_visual_selection()

    def _normal(self, key: str) -> None:
        # A pending "r" consumes the next key as the replacement character.
        if self._pending == "r":
            count = self._pending_count
            self._pending = None
            self._pending_count = 1
            if key in ("\r", "\n", "KEY_ENTER"):
                self._replace_chars_with_newline(count)
            elif key == "\t":
                self._replace_chars("\t", count)
            elif len(key) == 1 and key.isprintable():
                self._replace_chars(key, count)
            else:
                self.message = "Replace cancelled"
            return

        # A pending "g" waits for the second "g" (gg).
        if self._pending == "g":
            count = self._pending_count
            self._pending = None
            self._pending_count = 1
            if key == "g":
                self._goto_row(max(0, count - 1), first_nonblank=True)
                self.message = f"Line {max(0, count - 1) + 1}"
            else:
                self.message = "gg cancelled"
            return

        # Operators wait for a motion; dd/yy/cc/>>/<< are linewise.
        if self._pending in ("d", "y", "c", ">", "<"):
            operator = self._pending
            count = self._pending_count

            # A count may also follow the operator, as in "d2w".
            if key.isdigit() and (self._pending_digits or key != "0"):
                self._pending_digits += key
                self.message = f"{operator}{self._pending_digits}"
                self.app.invalidate()
                return

            if self._pending_digits:
                count *= int(self._pending_digits)
            self._pending = None
            self._pending_count = 1
            self._pending_digits = ""

            if key == "g":
                # Two-key motion "gg" after an operator (dgg, ygg, ...).
                self._pending = operator + "g"
                self.message = f"{operator}g..."
                self.app.invalidate()
                return

            if key == operator:
                row = self.current.text_area.buffer.document.cursor_position_row
                start, end = self._linewise_range(row, row + count - 1)
                self._apply_operator(operator, start, end, True)
                return

            if operator in (">", "<"):
                self.message = "Indent cancelled"
                return

            motion_key = key
            if operator == "c" and key == "w":
                # Vim's "cw" behaves like "ce": it does not consume the
                # whitespace after the word.
                motion_key = "e"
            motion = self._operator_motion_range(motion_key, count)
            if motion is None:
                self.message = f"Operator {operator} cancelled"
                return
            start, end, linewise = motion
            self._apply_operator(operator, start, end, linewise)
            return

        # The second half of an operator+motion "gg" command.
        if (
            self._pending is not None
            and len(self._pending) == 2
            and self._pending.endswith("g")
            and self._pending[0] in "dyc<>"
        ):
            operator = self._pending[0]
            self._pending = None
            self._pending_count = 1
            self._pending_digits = ""
            if key != "g":
                self.message = f"Operator {operator} cancelled"
                return
            row = self.current.text_area.buffer.document.cursor_position_row
            start, end = self._linewise_range(0, row)
            self._apply_operator(operator, start, end, True)
            return

        # Count prefix (a bare "0" is a motion, not a count).
        if key.isdigit() and (self._count or key != "0"):
            self._count += key
            self.message = f"Count: {self._count}"
            self.app.invalidate()
            return
        explicit_count = bool(self._count)
        count = int(self._count) if self._count else 1
        self._count = ""

        # Operators and multi-key commands.
        if key in ("d", "y", "c", ">", "<"):
            self._pending = key
            self._pending_count = count
            self._pending_digits = ""
            self.message = f"-- {key} --"
            self.app.invalidate()
            return

        if key == "g":
            self._pending = "g"
            self._pending_count = count
            self.message = "g..."
            self.app.invalidate()
            return

        if key == "r":
            self._pending = "r"
            self._pending_count = count
            self.message = "Replace character: press a key"
            self.app.invalidate()
            return

        self._run_normal(key, count, explicit_count=explicit_count)

    def _run_normal(
        self,
        key: str,
        count: int = 1,
        *,
        explicit_count: bool = False,
    ) -> None:
        area = self.current.text_area
        buf = area.buffer
        doc = buf.document
        pos = buf.cursor_position
        row = doc.cursor_position_row
        line_start = doc.translate_row_col_to_index(row, 0)
        line_end = doc.translate_row_col_to_index(row, len(doc.current_line))
        text = area.text
        total = self._line_count(text)

        if key in (
            "h", "j", "k", "l",
            "KEY_LEFT", "KEY_RIGHT", "KEY_UP", "KEY_DOWN",
            "0", "$", "^", "KEY_HOME", "KEY_END",
            "w", "b", "e",
        ):
            for _ in range(max(1, count)):
                self._move_cursor_key(key)

        elif key == "G":
            target_row = (
                min(total - 1, count - 1)
                if explicit_count
                else total - 1
            )
            self._goto_row(target_row, first_nonblank=True)
            self.message = f"Line {target_row + 1}"

        elif key in ("\r", "\n", "ENTER"):
            self._goto_row(min(total - 1, row + count), first_nonblank=True)

        elif key == "i":
            self._set_mode("INSERT")

        elif key == "a":
            if pos < line_end:
                buf.cursor_right()
            self._set_mode("INSERT")

        elif key == "A":
            buf.cursor_position = line_end
            self._set_mode("INSERT")

        elif key == "I":
            self._move_cursor_key("^")
            self._set_mode("INSERT")

        elif key == "o":
            self._open_line(above=False)

        elif key == "O":
            self._open_line(above=True)

        elif key == "x":
            self._delete_forward(count)

        elif key == "X":
            self._delete_backward(count)

        elif key == "D":
            self._apply_operator("d", pos, line_end, False)

        elif key == "C":
            self._apply_operator("c", pos, line_end, False)

        elif key == "Y":
            start, end = self._linewise_range(row, row + count - 1)
            self._apply_operator("y", start, end, True)

        elif key == "S":
            start, end = self._linewise_range(row, row + count - 1)
            self._apply_operator("c", start, end, True)

        elif key == "s":
            self._delete_forward(count, snapshot=False, clamp=False)
            self._set_mode("INSERT")

        elif key == "J":
            self._join_lines(count)

        elif key == "~":
            self._toggle_case(count)

        elif key == "u":
            for _ in range(max(1, count)):
                self.undo()

        elif key == "p":
            for _ in range(max(1, count)):
                self._paste_register(after=True)

        elif key == "P":
            for _ in range(max(1, count)):
                self._paste_register(after=False)

        elif key == "v":
            self._visual_anchor = pos
            self._visual_kind = "char"
            self._set_mode("VISUAL")
            self._update_visual_selection()

        elif key == "V":
            self._visual_anchor = pos
            self._visual_kind = "line"
            self._set_mode("VISUAL LINE")
            self._update_visual_selection()

        elif key == ":":
            self._open_command()

        elif key == "/":
            self._open_search()

        elif key == "?":
            self._open_search(reverse=True)

        elif key == "n":
            self._find_next(reverse=not self.search_forward)

        elif key == "N":
            self._find_next(reverse=self.search_forward)

        elif key in ("*", "#"):
            word = self._word_under_cursor()
            if not word:
                self.message = "No word under cursor"
            else:
                self.search_pattern = word
                self.search_forward = key == "*"
                self._find_next(reverse=key == "#")

        elif key == "R":
            self._set_mode("REPLACE")
            self.message = "-- REPLACE --"

    def undo(self) -> None:
        key = id(self.current)
        stack = self.undo_stacks[key]

        if not stack:
            self.message = "Already at oldest change"
            return

        current = self.current.text_area.text
        previous = stack.pop()
        self.redo_stacks[key].append(current)
        self._replace_text(previous)
        self.message = "Undo"

    def redo(self) -> None:
        key = id(self.current)
        stack = self.redo_stacks[key]

        if not stack:
            self.message = "Already at newest change"
            return

        current = self.current.text_area.text
        next_text = stack.pop()
        self.undo_stacks[key].append(current)
        self._replace_text(next_text)
        self.message = "Redo"

    def _open_command(self) -> None:
        self.command_buffer.text = ""
        self.message = ""
        self._set_mode("COMMAND")

    def _open_search(self, reverse: bool = False) -> None:
        self._search_reverse = reverse
        self.command_buffer.text = ""
        direction = "backward" if reverse else "forward"
        self.message = f"Search {direction}: enter pattern and press Enter"
        self._set_mode("SEARCH")

    def _find_next(self, reverse: bool = False) -> None:
        pattern = self.search_pattern

        if not pattern:
            self.message = "No previous search pattern"
            return

        buf = self.current.text_area.buffer
        text = buf.text
        start = buf.cursor_position
        haystack = text.lower() if self._ignorecase else text
        needle = pattern.lower() if self._ignorecase else pattern

        if reverse:
            index = haystack.rfind(needle, 0, max(0, start))
            if index < 0:
                index = haystack.rfind(needle)
        else:
            index = haystack.find(needle, min(len(haystack), start + 1))
            if index < 0:
                index = haystack.find(needle)

        if index >= 0:
            buf.cursor_position = index
            self.message = f"Found: {pattern}"
            self.app.invalidate()
        else:
            self.message = f"Pattern not found: {pattern}"

    def _save(self, filename: Optional[str] = None) -> bool:
        entry = self.current
        target_path = (
            Path(filename).expanduser()
            if filename
            else entry.path
        )

        if target_path is None:
            self.message = "No file name. Use :w filename"
            return False

        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)

            buffer = entry.text_area.buffer
            content = (
                buffer.text
                .replace("\r\n", "\n")
                .replace("\r", "\n")
            )

            # The buffer text no longer contains the final line terminator.
            # Non-empty buffers are always written with one, matching Vim.
            if content:
                data = content + "\n"
            else:
                data = "\n" if entry.final_newline else ""
            target_path.write_bytes(data.encode("utf-8"))

            # Update buffer metadata only after the write succeeds.
            if content != buffer.text:
                self._set_buffer_text(
                    buffer,
                    content,
                    buffer.cursor_position,
                )

            entry.path = target_path
            entry.name = str(target_path)
            entry.text_area.lexer = self._make_lexer(target_path)
            entry.saved_text = content
            entry.final_newline = data.endswith("\n")

            self.message = f'"{target_path}" written (LF)'
            return True

        except OSError as exc:
            self.message = f"Write error: {exc}"
            return False

    def _open_file(self, filename: str) -> None:
        if not filename:
            self.message = "Usage: :e filename"
            return

        path = Path(filename).expanduser()

        try:
            resolved = path.resolve()
            for i, entry in enumerate(self.buffers):
                if entry.path and entry.path.resolve() == resolved:
                    self._switch_buffer(i)
                    self.message = f"Buffer {i + 1}: {entry.name}"
                    return
        except OSError as exc:
            self.message = f"Open error: {exc}"
            return

        try:
            self._add_buffer(filename)
        except SystemExit as exc:
            self.message = str(exc.code or f"Unable to open: {filename}")
            return

        self._switch_buffer(len(self.buffers) - 1)
        self.message = f"Opened {filename}"

    def _switch_buffer(self, new_index: int) -> None:
        if not self.buffers:
            return

        # Finish the current edit session so typed-but-not-yet-snapshotted
        # changes do not get lost from the undo history.
        self._snapshot()
        self._clear_all_selections()
        self.current_index = new_index % len(self.buffers)
        self.mode = "NORMAL"
        self._refresh_layout()

        entry = self.current
        modified = " [+]" if entry.modified else ""
        self.message = (
            f"Buffer {self.current_index + 1}/{len(self.buffers)}: "
            f"{entry.name}{modified}"
        )

    def _refresh_layout(self) -> None:
        self.editor_window.content = self.current.text_area.control
        self.editor_window.left_margins = (
            [NumberedMargin()] if self._show_line_numbers else []
        )
        self._set_mode(self.mode)

    def _execute_command(self, command: str) -> None:
        command = command.strip()

        if not command:
            self._set_mode("NORMAL")
            return

        if command in ("q", "quit"):
            self._quit_editor(force=False)

        elif command in ("q!", "quit!"):
            self._quit_editor(force=True)

        elif command in ("w", "write"):
            self._save()

        elif command == "wq":
            # Save current buffer, then refuse to exit if another buffer
            # still contains unsaved changes.
            if self._save():
                self._quit_editor(force=False)

        elif command in ("x", "xit"):
            if not self.current.modified:
                self._quit_editor(force=False)
            elif self._save():
                self._quit_editor(force=False)

        elif command.startswith("w "):
            self._save(command[2:].strip())

        elif command == "e":
            self.message = "Usage: :e filename"

        elif command.startswith("e "):
            self._open_file(command[2:].strip())

        elif command in ("bn", "bnext"):
            self._switch_buffer(self.current_index + 1)

        elif command in ("bp", "bprev"):
            self._switch_buffer(self.current_index - 1)

        elif command in ("ls", "buffers"):
            names = [
                f"{i + 1}: {entry.name}"
                f"{'*' if i == self.current_index else ''}"
                f"{' [+]' if entry.modified else ''}"
                for i, entry in enumerate(self.buffers)
            ]
            self.message = " | ".join(names)

        elif command.startswith("buffer "):
            try:
                index = int(command.split(maxsplit=1)[1]) - 1
                if not 0 <= index < len(self.buffers):
                    raise ValueError
                self._switch_buffer(index)
            except ValueError:
                self.message = "Invalid buffer number"

        elif command == "set":
            self.message = "Usage: :set option[=value] (try :set all)"

        elif command.startswith("set "):
            self._set_option(command[4:].strip())

        elif command.startswith("s/") or command.startswith("%s/"):
            self._substitute(command)

        elif command in ("help", "h"):
            self.message = (
                "i/a/o/O insert | R replace | d/y/c/</> operators | "
                "counts, dd/yy/cc, gg/G, J, ~, r | / ? search, n/N next | "
                "paste keeps indent | :set all"
            )

        elif command.isdigit():
            self._goto_line(int(command))

        elif command.startswith("!"):
            self.message = "External shell commands are not enabled in this build"

        else:
            self.message = f"Not an editor command: {command}"

        if self.mode == "COMMAND":
            self._set_mode("NORMAL")

    _OPTION_ALIASES = {
        "ts": "tabstop",
        "sw": "shiftwidth",
        "et": "expandtab",
        "ai": "autoindent",
        "ic": "ignorecase",
        "nu": "number",
    }

    _TOGGLE_ATTRIBUTES = {
        "expandtab": "_expandtab",
        "autoindent": "_autoindent",
        "ignorecase": "_ignorecase",
        "number": "_show_line_numbers",
        "wrap": "_wrap_lines",
    }

    def _option_value(self, name: str) -> bool | int:
        if name == "tabstop":
            return self._tabstop
        if name == "shiftwidth":
            return self._shiftwidth
        return getattr(self, self._TOGGLE_ATTRIBUTES[name])

    def _set_toggle(self, name: str, enabled: bool) -> str:
        setattr(self, self._TOGGLE_ATTRIBUTES[name], enabled)

        if name == "number":
            self.editor_window.left_margins = (
                [NumberedMargin()] if enabled else []
            )
            return f"Line numbers {'enabled' if enabled else 'disabled'}"
        if name == "wrap":
            return f"Wrap {'enabled' if enabled else 'disabled'}"
        return f"{name} {'enabled' if enabled else 'disabled'}"

    def _apply_option(self, option: str) -> str:
        query = option.endswith("?")
        if query:
            option = option[:-1]

        if option == "all":
            flags = []
            for name in self._TOGGLE_ATTRIBUTES:
                if self._option_value(name):
                    flags.append(name)
                else:
                    flags.append("no" + name)
            return (
                f"tabstop={self._tabstop} shiftwidth={self._shiftwidth} "
                + " ".join(flags)
            )

        if "=" in option:
            name, value = option.split("=", 1)
            name = self._OPTION_ALIASES.get(name, name)

            if name in ("tabstop", "shiftwidth"):
                try:
                    number = int(value)
                except ValueError:
                    return f"Invalid value for {name}: {value}"
                if not 1 <= number <= 32:
                    return f"{name} must be between 1 and 32"
                if name == "tabstop":
                    self._tabstop = number
                else:
                    self._shiftwidth = number
                return f"{name}={number}"

            if name in self._TOGGLE_ATTRIBUTES:
                lowered = value.lower()
                if lowered in ("0", "off", "false", "no"):
                    return self._set_toggle(name, False)
                if lowered in ("1", "on", "true", "yes"):
                    return self._set_toggle(name, True)
                return f"Invalid value for {name}: {value}"

            return f"Unknown option: {name}"

        name = option
        enabled = True
        if name.startswith("no"):
            base = self._OPTION_ALIASES.get(name[2:], name[2:])
            if base in self._TOGGLE_ATTRIBUTES:
                name = base
                enabled = False

        name = self._OPTION_ALIASES.get(name, name)

        if name in ("tabstop", "shiftwidth"):
            return f"{name}={self._option_value(name)}"

        if name in self._TOGGLE_ATTRIBUTES:
            if query:
                value = self._option_value(name)
                return name if value else "no" + name
            return self._set_toggle(name, enabled)

        return f"Unknown option: {option}"

    def _set_option(self, option: str) -> None:
        tokens = option.split()
        if not tokens:
            self.message = "Usage: :set option[=value] (try :set all)"
            return

        messages = [self._apply_option(token) for token in tokens]
        self.message = "; ".join(message for message in messages if message)
        self.app.invalidate()

    def _substitute(self, command: str) -> None:
        # Supports literal :s/old/new[/g] on the current line and
        # :%s/old/new[/g] across the whole buffer. Escaped delimiters
        # and regular-expression syntax are intentionally not supported.
        match = re.fullmatch(r"(%?)s/([^/]*)/([^/]*)/([g]*)", command)

        if not match:
            self.message = "Usage: :s/old/new/ or :%s/old/new/g"
            return

        global_scope, old, new, flags = match.groups()

        if not old:
            self.message = "Empty search pattern"
            return

        buf = self.current.text_area.buffer
        text = buf.text

        lines = text.split("\n")
        if global_scope:
            first_row, last_row = 0, len(lines) - 1
        else:
            first_row = last_row = buf.document.cursor_position_row

        substitutions = 0
        for i in range(first_row, last_row + 1):
            if self._ignorecase:
                pattern = re.compile(re.escape(old), re.IGNORECASE)
                count = len(pattern.findall(lines[i]))
                if count == 0:
                    continue
                if "g" in flags:
                    lines[i] = pattern.sub(lambda _match: new, lines[i])
                    substitutions += count
                else:
                    lines[i] = pattern.sub(lambda _match: new, lines[i], count=1)
                    substitutions += 1
                continue

            count = lines[i].count(old)
            if count == 0:
                continue
            if "g" in flags:
                lines[i] = lines[i].replace(old, new)
                substitutions += count
            else:
                lines[i] = lines[i].replace(old, new, 1)
                substitutions += 1

        if substitutions == 0:
            self.message = "Pattern not found"
            return

        self._replace_text("\n".join(lines), record_undo=True)
        self.message = f"{substitutions} substitution(s)"

    def _goto_line(self, number: int) -> None:
        lines = self.current.text_area.text.split("\n")
        number = max(1, min(number, len(lines)))
        position = sum(len(line) + 1 for line in lines[:number - 1])
        self.current.text_area.buffer.cursor_position = position
        self.message = f"Line {number}"
        self.app.invalidate()

    def _quit_editor(self, force: bool = False) -> None:
        modified = [
            entry.name for entry in self.buffers if entry.modified
        ]

        if modified and not force:
            self.message = (
                "Unsaved changes. Use :q! to discard "
                "or save all modified buffers before quitting"
            )
            return

        self._exit_requested = True

        # Application.exit() is only valid while the application is running.
        if self.app.is_running:
            self.app.exit()

    def _register_bindings(self) -> None:
        kb = self.kb

        @kb.add("c-c", eager=True)
        def interrupt(event):
            if self.mode in ("VISUAL", "VISUAL LINE"):
                self._copy_selection()
                return
            if self.mode in ("INSERT", "REPLACE"):
                self._snapshot()
            self.message = "Use :q to quit"
            self._set_mode("NORMAL")

        @kb.add("escape", eager=True)
        def escape(event):
            if self.mode in ("INSERT", "REPLACE"):
                self._snapshot()
                self._set_mode("NORMAL")
            elif self.mode in ("VISUAL", "VISUAL LINE"):
                self._set_mode("NORMAL")
            elif self.mode in ("COMMAND", "SEARCH"):
                self.command_buffer.text = ""
                self._set_mode("NORMAL")
            else:
                self._set_mode("NORMAL")

        @kb.add(
            Keys.BracketedPaste,
            filter=Condition(lambda: self.mode in ("INSERT", "REPLACE")),
            eager=True,
        )
        def bracketed_paste(event):
            data = event.data
            if not data:
                return

            data = self._prepare_paste(event.current_buffer, data)
            if not data:
                return

            if self.mode == "REPLACE":
                self._replace_insert_text(data)
            else:
                event.current_buffer.insert_text(data)

            self._snapshot()
            self.message = f"Pasted {len(data)} character(s)"
            self.app.invalidate()

        @kb.add(
            Keys.BracketedPaste,
            filter=Condition(lambda: self.mode == "NORMAL"),
            eager=True,
        )
        def bracketed_paste_normal(event):
            data = event.data
            if not data:
                return

            buf = self.current.text_area.buffer
            data = self._prepare_paste(buf, data)
            if not data:
                return
            pos = buf.cursor_position
            new_text = buf.text[:pos] + data + buf.text[pos:]
            cursor = min(len(new_text), pos + len(data))
            if cursor > pos:
                cursor -= 1
            self._set_buffer_text(buf, new_text, cursor)
            self._snapshot()

            self.message = f"Pasted {len(data)} character(s)"
            self.app.invalidate()

        @kb.add(
            "enter",
            filter=Condition(lambda: self.mode in ("INSERT", "REPLACE")),
            eager=True,
        )
        def insert_newline(event):
            self._insert_newline()
            if self.mode == "REPLACE":
                self._replace_origin.clear()

        @kb.add(
            "tab",
            filter=Condition(lambda: self.mode == "INSERT"),
            eager=True,
        )
        def insert_tab(event):
            self._insert_tab()

        @kb.add(
            Keys.BackTab,
            filter=Condition(lambda: self.mode in ("INSERT", "REPLACE")),
            eager=True,
        )
        def insert_backtab(event):
            self._outdent_current_line(replace=self.mode == "REPLACE")

        @kb.add(
            Keys.ControlH,
            filter=Condition(lambda: self.mode == "REPLACE"),
            eager=True,
        )
        def replace_backspace(event):
            self._replace_backspace()

        @kb.add(
            Keys.Delete,
            filter=Condition(lambda: self.mode == "REPLACE"),
            eager=True,
        )
        def replace_delete(event):
            self._replace_delete()

        @kb.add(
            "tab",
            filter=Condition(lambda: self.mode == "REPLACE"),
            eager=True,
        )
        def replace_tab(event):
            self._insert_tab(replace=True)

        for literal in ("n", "N", "/", "?"):
            @kb.add(
                literal,
                filter=Condition(lambda: self.mode == "REPLACE"),
                eager=True,
            )
            def replace_literal(event, _literal=literal):
                self._replace_char_at_cursor(_literal)

        @kb.add(
            "<any>",
            filter=Condition(lambda: self.mode == "REPLACE"),
            eager=True,
        )
        def replace_char(event):
            key = event.key_sequence[0].key
            data = event.data
            buf = event.current_buffer

            if key == Keys.Escape or data == "\x1b":
                self._snapshot()
                self._set_mode("NORMAL")

            elif key == Keys.BracketedPaste:
                data = self._prepare_paste(buf, data)
                if data:
                    self._replace_insert_text(data)
                    self._snapshot()
                    self.message = f"Pasted {len(data)} character(s)"
                    self.app.invalidate()

            elif key in (Keys.ControlM, Keys.ControlJ):
                buf.insert_text("\n")
                self._replace_origin.clear()
                self._snapshot()

            elif key == Keys.ControlH:  # Backspace
                self._replace_backspace()

            elif key == Keys.Delete:
                self._replace_delete()

            elif key in (
                Keys.Left, Keys.Right, Keys.Up, Keys.Down,
                Keys.Home, Keys.End,
            ):
                self._replace_origin.clear()
                movement = {
                    Keys.Left: "KEY_LEFT",
                    Keys.Right: "KEY_RIGHT",
                    Keys.Up: "KEY_UP",
                    Keys.Down: "KEY_DOWN",
                    Keys.Home: "KEY_HOME",
                    Keys.End: "KEY_END",
                }[key]
                self._move_cursor_key(movement, insert=True)

            elif key == Keys.ControlI:  # Tab
                self._insert_tab(replace=True)

            elif key == Keys.ControlC:
                self._snapshot()
                self.message = "Use :q to quit"
                self._set_mode("NORMAL")

            elif key == Keys.ControlS:
                self._save()

            elif key == Keys.ControlZ:
                self._snapshot()
                self._set_mode("NORMAL")
                self.undo()

            elif key == Keys.ControlY:
                self.redo()

            elif key == Keys.ControlN:
                self._switch_buffer(self.current_index + 1)

            elif key == Keys.ControlP:
                self._switch_buffer(self.current_index - 1)

            elif len(data) == 1 and data.isprintable():
                self._replace_char_at_cursor(data)

        @kb.add(
            "enter",
            filter=Condition(lambda: self.mode in ("COMMAND", "SEARCH")),
        )
        def command_enter(event):
            value = self.command_buffer.text
            self.command_buffer.text = ""

            if self.mode == "SEARCH":
                if value:
                    self.search_pattern = value
                self.search_forward = not self._search_reverse
                self._set_mode("NORMAL")
                self._find_next(reverse=self._search_reverse)
            else:
                self._execute_command(value)

        normal_filter = Condition(lambda: self.mode == "NORMAL")

        @kb.add("enter", filter=normal_filter, eager=True)
        def normal_enter(event):
            # Mostly used to complete "r<CR>"; otherwise Enter does nothing
            # remarkable in Normal mode.
            self._normal("\r")

        @kb.add("tab", filter=normal_filter, eager=True)
        def normal_tab(event):
            # Mostly used to complete "r<Tab>".
            self._normal("\t")

        @kb.add("v", filter=normal_filter, eager=True)
        def enter_visual(event):
            self._normal("v")

        @kb.add("V", filter=normal_filter, eager=True)
        def enter_visual_line(event):
            self._normal("V")

        @kb.add("n", filter=normal_filter, eager=True)
        def search_next_key(event):
            self._normal("n")

        @kb.add("N", filter=normal_filter, eager=True)
        def search_previous_key(event):
            self._normal("N")

        @kb.add("/", filter=normal_filter, eager=True)
        def search_forward_key(event):
            self._normal("/")

        @kb.add("?", filter=normal_filter, eager=True)
        def search_backward_key(event):
            self._normal("?")

        @kb.add("<any>", filter=normal_filter)
        def normal_any(event):
            key = event.data
            if len(key) == 1 and key not in ("v", "V", "n", "N", "/", "?"):
                self._normal(key)

        visual_filter = Condition(
            lambda: self.mode in ("VISUAL", "VISUAL LINE")
        )

        @kb.add("<any>", filter=visual_filter)
        def visual_any(event):
            key = event.key_sequence[0].key
            if key == Keys.Escape or event.data == "\x1b":
                self._set_mode("NORMAL")
                return

            movement = {
                Keys.Left: "KEY_LEFT",
                Keys.Right: "KEY_RIGHT",
                Keys.Up: "KEY_UP",
                Keys.Down: "KEY_DOWN",
                Keys.Home: "KEY_HOME",
                Keys.End: "KEY_END",
            }.get(key)
            if movement is not None:
                self._visual(movement)
                return

            if len(event.data) == 1:
                self._visual(event.data)

        # Prevent prompt_toolkit's read-only incremental-search bindings from
        # taking over these keys while a Visual selection is active.
        @kb.add("n", filter=visual_filter, eager=True)
        @kb.add("N", filter=visual_filter, eager=True)
        @kb.add("/", filter=visual_filter, eager=True)
        @kb.add("?", filter=visual_filter, eager=True)
        def visual_search_keys(event):
            self.message = "Press Esc, then / or ? to search"

        arrow_map = {
            "left": "KEY_LEFT",
            "right": "KEY_RIGHT",
            "up": "KEY_UP",
            "down": "KEY_DOWN",
            "home": "KEY_HOME",
            "end": "KEY_END",
        }

        for key_name, mapped in arrow_map.items():
            @kb.add(
                key_name,
                filter=Condition(
                    lambda: self.mode in (
                        "NORMAL", "VISUAL", "VISUAL LINE"
                    )
                ),
                eager=True,
            )
            def arrows(event, _mapped=mapped):
                if self.mode in ("VISUAL", "VISUAL LINE"):
                    self._visual(_mapped)
                else:
                    self._normal(_mapped)

        @kb.add("c-s", eager=True)
        def save_shortcut(event):
            self._save()

        @kb.add("c-z", eager=True)
        def undo_shortcut(event):
            if self.mode in ("INSERT", "REPLACE"):
                self._snapshot()
                self._set_mode("NORMAL")
            self.undo()

        @kb.add("c-y", eager=True)
        def redo_shortcut(event):
            self.redo()

        @kb.add("c-n", eager=True)
        def next_buffer(event):
            self._switch_buffer(self.current_index + 1)

        @kb.add("c-p", eager=True)
        def previous_buffer(event):
            self._switch_buffer(self.current_index - 1)

    def run(self) -> None:
        if self._exit_requested:
            return

        self._install_paste_burst_detection()
        try:
            self.app.run()
        except (KeyboardInterrupt, EOFError):
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pyvim",
        description=(
            "PyVim — a terminal-native mode-based text editor written in Python.\n"
            "Run without a filename to open an empty editing buffer."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  pyvim                         Open an empty editor
  pyvim main.py                 Open a file
  pyvim main.py notes.txt       Open multiple files as buffers
  pyvim --clean main.py         Start with default settings
  pyvim --no-autoindent main.py Start without auto-indent

Normal-mode keys:
  i/a/o/O       Enter Insert mode (o/O auto-indent)
  R             Enter Replace mode (overwrite, Esc to return)
  h/j/k/l       Move cursor
  w/b/e         Word navigation
  0/^/$         Line navigation
  gg/G          First/last line (counts: 3G)
  x/X           Delete character forward/backward
  d/y/c         Delete/yank/change (dd, yy, cc, dw, d$, dgg, ...)
  >/<           Indent/outdent lines (>>, <<, >j, ...)
  J             Join lines
  ~             Toggle character case
  r{char}       Replace character(s)
  u / Ctrl+Z    Undo
  Ctrl+Y        Redo
  p/P           Paste register
  v/V           Visual selection (character/line)
  y             Copy selection (also Ctrl+C)
  d/x           Cut/delete selection
  c             Cut selection and enter Insert mode
  >/<, J, ~     Indent, join, or toggle case of a selection
  o             Swap selection ends
  :             Command line
  / ?           Search forward/backward
  n/N           Next/previous match
  Esc           Return to Normal mode

Insert/Replace keys:
  Tab           Insert tab/spaces (honours tabstop and expandtab)
  Shift+Tab     Outdent the current line
  Enter         New line with auto-indent
  Paste         Indent hasil paste tidak menumpuk (auto-indent aman)
  Ctrl+S        Save
  Ctrl+N/P      Next/previous buffer

Ex commands:
  :w, :q, :wq, :q!, :x, :e FILE, :bn, :bp, :ls, :buffer N
  :set number, :set nonumber, :set wrap, :set nowrap
  :set tabstop=8, :set shiftwidth=4, :set expandtab/noexpandtab
  :set autoindent/noautoindent, :set ignorecase/noignorecase, :set all
  :s/old/new/, :%s/old/new/g, :{line}, :help

Reserved CLI options (accepted for compatibility):
  --noplugin, --config PATH, -u FILE
""",
    )

    parser.add_argument("files", nargs="*", metavar="FILE", help="file(s) to open")
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {VERSION}",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="start without user configuration (no config is loaded yet)",
    )
    parser.add_argument(
        "--no-autoindent",
        "-n-ai",
        "-na",
        action="store_true",
        help="start with auto-indent disabled (same as :set noautoindent)",
    )
    parser.add_argument(
        "--noplugin",
        action="store_true",
        help="reserved; plugins are not implemented",
    )
    parser.add_argument(
        "--config",
        metavar="PATH",
        help="reserved; configuration loading is not implemented",
    )
    parser.add_argument(
        "-u",
        metavar="FILE",
        dest="vimrc",
        help="reserved; configuration loading is not implemented",
    )
    parser.add_argument(
        "--cmd",
        action="append",
        default=[],
        metavar="COMMAND",
        help="execute an editor command before entering the UI",
    )

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        editor = PyVim(
            args.files,
            clean=args.clean,
            autoindent=not args.no_autoindent,
        )

        for command in args.cmd:
            editor._execute_command(command)
            if editor._exit_requested:
                break

        editor.run()
        return 0

    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"PyVim: fatal error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
