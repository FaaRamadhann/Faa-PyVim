#!/usr/bin/env python3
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
import codecs
import contextvars
import errno
import hashlib
import os
import re
import secrets
import stat
import sys
from bisect import bisect_left
from collections import deque
from dataclasses import dataclass, field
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
VERSION = "0.5.1"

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

DEFAULT_ENCODING = "utf-8"
DEFAULT_MAX_FILE_SIZE = 10 * 1024 * 1024
DEFAULT_UNDO_LEVELS = 500
DEFAULT_UNDO_MAX_CHARS = 50_000_000

EOL_PATTERN = re.compile(r"\r\n|\r|\n")


class FileLoadError(Exception):
    """Raised when a file cannot be opened safely as an editable buffer."""


class ExternalChangeError(Exception):
    """Raised when a file changed on disk after this buffer loaded/saved it."""


def parse_size(value: str) -> int:
    """Parse a byte count such as ``1048576`` or ``10M`` (K/M/G suffix)."""
    text = value.strip().upper()
    suffix = text[-1:] if text else ""
    multiplier = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}.get(suffix)
    number = text[:-1] if multiplier else text
    try:
        parsed = int(number)
    except ValueError as exc:
        raise ValueError(f"invalid size: {value!r}") from exc
    if parsed < 0:
        raise ValueError(f"size must not be negative: {value!r}")
    return parsed * (multiplier or 1)


@dataclass
class HistoryEntry:
    """One undoable change: text and cursor before and after the change."""

    before_text: str
    before_cursor: int
    after_text: str
    after_cursor: int


@dataclass
class FileFingerprint:
    """Identity of a file on disk, used for external modification checks."""

    size: int
    mtime_ns: int
    inode: int
    device: int
    sha256: str


def normalize_encoding(name: Optional[str]) -> str:
    """Return the canonical codec name for *name* (default UTF-8)."""
    candidate = (name or DEFAULT_ENCODING).strip()
    if not candidate:
        candidate = DEFAULT_ENCODING
    try:
        return codecs.lookup(candidate).name
    except LookupError as exc:
        raise FileLoadError(
            f"unknown encoding {candidate!r}; use a Python codec name such as "
            "utf-8, latin-1, cp1252, or utf-16"
        ) from exc


def _allows_nul_in_raw(encoding: str) -> bool:
    return encoding.startswith(("utf-16", "utf-32"))


def _looks_binary_text(text: str) -> bool:
    """True when decoded text contains NUL or disallowed control characters.

    Tabs, newlines, carriage returns, form feeds and vertical tabs are normal
    text characters; other C0 controls and DEL indicate binary data that
    should not be silently loaded as source text.
    """
    for char in text:
        if char in "\t\n\r\f\v":
            continue
        code = ord(char)
        if code < 0x20 or code == 0x7F:
            return True
    return False


def decode_bytes(
    raw: bytes, encoding: Optional[str], path: Path
) -> tuple[str, str]:
    """Strictly decode *raw* and report the effective encoding used on save.

    UTF-8 is the default. A UTF-8 BOM is detected and preserved by switching
    the effective codec to ``utf-8-sig``. Other encodings must be requested
    explicitly. Decoding never uses ``errors="replace"``.
    """
    canonical = normalize_encoding(encoding)
    decoder = canonical
    effective = canonical

    if canonical in ("utf-8", "utf-8-sig"):
        if raw.startswith(b"\xef\xbb\xbf"):
            decoder = "utf-8-sig"
            effective = "utf-8-sig"
        elif canonical == "utf-8-sig":
            decoder = "utf-8-sig"
            effective = "utf-8-sig"

    try:
        text = raw.decode(decoder, errors="strict")
    except UnicodeError as exc:
        offset = getattr(exc, "start", 0) or 0
        bad_byte = raw[offset] if 0 <= offset < len(raw) else 0
        raise FileLoadError(
            f"cannot open '{path}': decoding as {canonical} failed at byte "
            f"{offset} (0x{bad_byte:02x}): {exc}; file was not opened to "
            "avoid data loss. Reopen it with an explicit encoding, for "
            f"example: pyvim --encoding latin-1 '{path}' or "
            f"pyvim --encoding utf-16 '{path}'"
        ) from exc
    except LookupError as exc:
        raise FileLoadError(
            f"cannot open '{path}': encoding {canonical!r} is not available"
        ) from exc

    return text, effective


def _binary_error(path: Path) -> FileLoadError:
    return FileLoadError(
        f"cannot open '{path}': looks like a binary file (NUL/control bytes). "
        "It was not opened as source text to avoid corruption or data loss."
    )


def split_line_terminators(text: str) -> tuple[str, list[str]]:
    """Split decoded file text into canonical buffer text and terminators.

    The canonical text always uses ``\\n`` between lines and drops a single
    final terminator; ``terminators`` has one entry per canonical line: the
    terminator that followed that line in the original file (the entry for
    the last line is ``""`` when the file had no final newline).
    """
    parts = EOL_PATTERN.split(text)
    separators = [match.group(0) for match in EOL_PATTERN.finditer(text)]

    if text.endswith(("\n", "\r")):
        # A trailing terminator produces one empty trailing part; that
        # terminator is metadata for the preceding line, not a new line.
        parts.pop()
        final = separators.pop() if separators else ""
    else:
        final = ""

    canonical = "\n".join(parts)
    return canonical, separators + [final]


def dominant_eol(terminators: list[str]) -> str:
    """Return the most common non-empty terminator (first one wins ties)."""
    counts: dict[str, int] = {}
    order: list[str] = []
    for term in terminators:
        if not term:
            continue
        if term not in counts:
            counts[term] = 0
            order.append(term)
        counts[term] += 1
    if not order:
        return "\n"
    best = order[0]
    for term in order[1:]:
        if counts[term] > counts[best]:
            best = term
    return best


def _match_lines_greedy(
    base_lines: list[str],
    current_lines: list[str],
    a_lo: int,
    a_hi: int,
    b_lo: int,
    b_hi: int,
    matches: list[tuple[int, int]],
) -> None:
    """Match equal lines in order in linear time.

    Used as the bounded fallback when a region has no unique anchor lines
    (for example files made entirely of repeated/blank lines). Each base line
    is consumed at most once; occurrence queues make the scan O(a + b).
    """
    occurrences: dict[str, deque[int]] = {}
    for base_index in range(a_lo, a_hi):
        occurrences.setdefault(base_lines[base_index], deque()).append(base_index)
    cursor = a_lo
    for current_index in range(b_lo, b_hi):
        queue = occurrences.get(current_lines[current_index])
        if not queue:
            continue
        while queue and queue[0] < cursor:
            queue.popleft()
        if queue:
            base_index = queue.popleft()
            matches.append((base_index, current_index))
            cursor = base_index + 1


def _match_line_pairs(
    base_lines: list[str], current_lines: list[str]
) -> list[tuple[int, int]]:
    """Return monotonic (base_index, current_index) pairs of matching lines.

    This is a patience-diff style matcher: common prefixes/suffixes and unique
    anchors (longest increasing subsequence of unique line positions) are
    matched first, recursively splitting the remaining regions. Regions
    without unique anchors fall back to the linear greedy matcher above.
    Recursion depth is capped so pathological inputs stay bounded and
    practical even when every line is identical. Duplicate/moved lines are
    resolved deterministically (in-order unique anchors first, then greedy
    in-order occurrences, then the remaining baseline occurrences in order).
    """
    matches: list[tuple[int, int]] = []
    max_depth = 32

    def solve(
        a_lo: int,
        a_hi: int,
        b_lo: int,
        b_hi: int,
        depth: int,
    ) -> None:
        while a_lo < a_hi and b_lo < b_hi and base_lines[a_lo] == current_lines[b_lo]:
            matches.append((a_lo, b_lo))
            a_lo += 1
            b_lo += 1

        suffix = 0
        while (
            a_lo < a_hi
            and b_lo < b_hi
            and base_lines[a_hi - 1] == current_lines[b_hi - 1]
        ):
            a_hi -= 1
            b_hi -= 1
            suffix += 1

        if a_lo < a_hi and b_lo < b_hi:
            if depth >= max_depth:
                _match_lines_greedy(
                    base_lines, current_lines, a_lo, a_hi, b_lo, b_hi, matches
                )
            else:
                base_pos: dict[str, int] = {}
                for base_index in range(a_lo, a_hi):
                    line = base_lines[base_index]
                    if line in base_pos:
                        base_pos[line] = -1
                    else:
                        base_pos[line] = base_index
                current_pos: dict[str, int] = {}
                for current_index in range(b_lo, b_hi):
                    line = current_lines[current_index]
                    if line in current_pos:
                        current_pos[line] = -1
                    else:
                        current_pos[line] = current_index

                pairs = [
                    (base_index, current_pos[line])
                    for line, base_index in base_pos.items()
                    if base_index >= a_lo
                    and current_pos.get(line, -1) >= b_lo
                ]
                pairs.sort()
                anchors: list[tuple[int, int]] = []
                if pairs:
                    tails: list[int] = []
                    tail_indices: list[int] = []
                    previous = [-1] * len(pairs)
                    for pair_index, (_base_index, current_index) in enumerate(pairs):
                        slot = bisect_left(tails, current_index)
                        if slot == len(tails):
                            tails.append(current_index)
                            tail_indices.append(pair_index)
                        else:
                            tails[slot] = current_index
                            tail_indices[slot] = pair_index
                        previous[pair_index] = (
                            tail_indices[slot - 1] if slot > 0 else -1
                        )
                    anchor_index = tail_indices[-1]
                    while anchor_index != -1:
                        anchors.append(pairs[anchor_index])
                        anchor_index = previous[anchor_index]
                    anchors.reverse()

                if not anchors:
                    _match_lines_greedy(
                        base_lines,
                        current_lines,
                        a_lo,
                        a_hi,
                        b_lo,
                        b_hi,
                        matches,
                    )
                else:
                    previous_base, previous_current = a_lo, b_lo
                    for anchor_base, anchor_current in anchors:
                        solve(
                            previous_base,
                            anchor_base,
                            previous_current,
                            anchor_current,
                            depth + 1,
                        )
                        matches.append((anchor_base, anchor_current))
                        previous_base = anchor_base + 1
                        previous_current = anchor_current + 1
                    solve(
                        previous_base,
                        a_hi,
                        previous_current,
                        b_hi,
                        depth + 1,
                    )

        for offset in range(suffix):
            matches.append((a_hi + offset, b_hi + offset))

    solve(0, len(base_lines), 0, len(current_lines), 0)
    return matches


def reconcile_terminators(
    base_lines: list[str],
    base_terminators: list[str],
    default_eol: str,
    current_lines: list[str],
    *,
    preserve_final_newline: bool,
    current_text: str,
) -> list[str]:
    """Reconstruct one terminator per current line from the saved baseline.

    Policy (documented in README.md):

    * Lines whose text still matches a line from the last load/save keep that
      line's original terminator, including moved lines and mixed-EOL files.
    * New or changed lines take the terminator of the previous line in the
      current buffer (or the file's default EOL for the first line).
    * A changed last line keeps the file's original final-newline status.
      Appending a new line after the previous last line gives the new line
      the previous line's terminator (or the default EOL).
    * New unnamed buffers default to a final newline for non-empty content,
      so ``:w file`` writes ``abc\\n``; an empty buffer writes an empty file.
    """
    count = len(current_lines)
    if count == 0:
        return []

    fallback_eol = default_eol or "\n"
    matched: list[Optional[str]] = [None] * count
    used_base: set[int] = set()
    base_index_at_current: dict[int, int] = {}

    if base_lines:
        for base_index, current_index in _match_line_pairs(base_lines, current_lines):
            if (
                base_index < 0
                or base_index >= len(base_lines)
                or current_index < 0
                or current_index >= count
                or base_index in used_base
                or matched[current_index] is not None
                or base_lines[base_index] != current_lines[current_index]
            ):
                continue
            matched[current_index] = (
                base_terminators[base_index]
                if base_index < len(base_terminators)
                else ""
            )
            used_base.add(base_index)
            base_index_at_current[current_index] = base_index

        # Lines that were moved or duplicated but are otherwise unchanged
        # still deserve their original terminator. Keep a deque per text so
        # repeated lines stay O(1) per match instead of quadratic.
        remaining: dict[str, deque[int]] = {}
        for base_index, line in enumerate(base_lines):
            if base_index in used_base:
                continue
            remaining.setdefault(line, deque()).append(base_index)
        for current_index, line in enumerate(current_lines):
            if matched[current_index] is not None:
                continue
            candidates = remaining.get(line)
            if not candidates:
                continue
            base_index = candidates.popleft()
            matched[current_index] = (
                base_terminators[base_index]
                if base_index < len(base_terminators)
                else ""
            )
            used_base.add(base_index)
            base_index_at_current[current_index] = base_index

    last_base_index = len(base_lines) - 1 if base_lines else -1
    base_last_moved_up = any(
        base_index == last_base_index and current_index < count - 1
        for current_index, base_index in base_index_at_current.items()
    )

    resolved: list[str] = []
    for index in range(count):
        is_last = index == count - 1
        previous = resolved[index - 1] if index > 0 else None
        term = matched[index]

        if term is not None:
            if not is_last and not term:
                term = previous or fallback_eol
        else:
            if is_last:
                if not preserve_final_newline:
                    if count == 1 and current_text == "":
                        term = ""
                    else:
                        term = previous or fallback_eol
                elif base_lines and not base_last_moved_up:
                    term = base_terminators[-1] if base_terminators else ""
                else:
                    term = previous or fallback_eol
            else:
                term = previous or fallback_eol

        if not isinstance(term, str):
            term = fallback_eol
        resolved.append(term)

    return resolved


def eol_label(terminators: list[str]) -> str:
    kinds = {term for term in terminators if term}
    if not kinds:
        return "no EOL"
    if kinds == {"\n"}:
        return "LF"
    if kinds == {"\r\n"}:
        return "CRLF"
    if kinds == {"\r"}:
        return "CR"
    return "mixed EOL"


def canonical_path_key(path: Path) -> str:
    """Normalised key used to detect duplicate buffer paths."""
    expanded = path.expanduser()
    try:
        resolved = expanded.resolve(strict=False)
    except OSError:
        resolved = Path(os.path.abspath(str(expanded)))
    return os.path.normcase(str(resolved))


def fingerprint_path_key(path: Path) -> str:
    """Key for the real target path (symlinks resolved) of a file."""
    return os.path.normcase(os.path.realpath(str(path.expanduser())))


def resolve_symlink_target(path: Path) -> Path:
    """Return the real file to update, never the symlink itself."""
    expanded = path.expanduser()
    try:
        if expanded.is_symlink():
            return Path(os.path.realpath(str(expanded)))
    except OSError:
        pass
    return expanded


def make_fingerprint_from_stat(
    info: os.stat_result, raw: bytes
) -> FileFingerprint:
    return FileFingerprint(
        size=info.st_size,
        mtime_ns=getattr(info, "st_mtime_ns", int(info.st_mtime * 1_000_000_000)),
        inode=getattr(info, "st_ino", 0),
        device=getattr(info, "st_dev", 0),
        sha256=hashlib.sha256(raw).hexdigest(),
    )


def make_fingerprint(path: Path, raw: bytes) -> Optional[FileFingerprint]:
    try:
        info = path.stat()
    except OSError:
        return None
    return make_fingerprint_from_stat(info, raw)


def _too_large_error(
    path: Path, size: int, limit: int, *, at_least: bool = False
) -> FileLoadError:
    amount = f"at least {size} bytes" if at_least else f"{size} bytes"
    return FileLoadError(
        f"cannot open '{path}': file is too large "
        f"({amount}; limit {limit} bytes). "
        "It was not opened to protect file integrity. "
        "Raise the limit with --max-file-size SIZE or "
        f":set maxfilesize={size} and try again."
    )


def _file_metadata_key(info: os.stat_result) -> tuple[int, int, int, int]:
    return (
        getattr(info, "st_dev", 0),
        getattr(info, "st_ino", 0),
        info.st_size,
        getattr(info, "st_mtime_ns", int(info.st_mtime * 1_000_000_000)),
    )


def _changed_while_loading_error(path: Path) -> FileLoadError:
    return FileLoadError(
        f"cannot open '{path}': file changed or was replaced while being "
        "loaded; it was not opened to avoid an inconsistent buffer. Try again."
    )


def read_file_snapshot(
    path: Path, max_size: int
) -> tuple[bytes, FileFingerprint, int]:
    """Open *path* once and read a consistent, size-limited snapshot.

    Metadata comes from fstat on the same descriptor used for reading; the
    configured limit is enforced both before and while reading (at most
    max_size + 1 bytes are requested). After reading, fstat and the path are
    checked again to detect in-place mutation or replacement during loading.
    The fingerprint is built from the same stat metadata and bytes that were
    read, so it cannot describe a different file than the loaded text.
    """
    flags = os.O_RDONLY
    for optional_flag in ("O_BINARY", "O_CLOEXEC", "O_NONBLOCK"):
        flag_value = getattr(os, optional_flag, 0)
        if flag_value:
            flags |= flag_value
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EPERM) and path.is_dir():
            raise FileLoadError(
                f"cannot open '{path}': not a regular file"
            ) from exc
        raise

    try:
        info_before = os.fstat(fd)
        if not stat.S_ISREG(info_before.st_mode):
            raise FileLoadError(f"cannot open '{path}': not a regular file")
        if max_size and info_before.st_size > max_size:
            raise _too_large_error(path, info_before.st_size, max_size)

        chunks: list[bytes] = []
        total = 0
        limit = max_size + 1 if max_size else None
        while True:
            if limit is None:
                want = 1024 * 1024
            else:
                want = min(1024 * 1024, limit - total)
                if want <= 0:
                    break
            chunk = os.read(fd, want)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if limit is not None and total >= limit:
                break
        raw = b"".join(chunks)
        if max_size and len(raw) > max_size:
            # The extra byte was detected while reading: refuse immediately.
            raise _too_large_error(path, len(raw), max_size, at_least=True)

        info_after = os.fstat(fd)
        if (
            _file_metadata_key(info_before) != _file_metadata_key(info_after)
            or info_after.st_size != len(raw)
        ):
            raise _changed_while_loading_error(path)
    finally:
        os.close(fd)

    try:
        path_info = os.stat(path)
    except OSError as exc:
        raise _changed_while_loading_error(path) from exc
    if _file_metadata_key(path_info) != _file_metadata_key(info_after):
        raise _changed_while_loading_error(path)

    return raw, make_fingerprint_from_stat(info_after, raw), len(raw)


def file_fingerprint(path: Path) -> Optional[FileFingerprint]:
    try:
        info = path.stat()
    except OSError:
        return None
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return None
    return FileFingerprint(
        size=info.st_size,
        mtime_ns=getattr(info, "st_mtime_ns", int(info.st_mtime * 1_000_000_000)),
        inode=getattr(info, "st_ino", 0),
        device=getattr(info, "st_dev", 0),
        sha256=digest.hexdigest(),
    )


def _create_exclusive_temp_file(parent: Path, target_name: str) -> tuple[int, Path]:
    """Create a new temp file in *parent* without clobbering existing files.

    Requested mode 0o666 lets the kernel apply the process umask naturally
    (unlike tempfile.mkstemp, which hard-codes 0o600). O_EXCL guarantees a
    collision never truncates or overwrites an existing file. The global
    process umask is never read or modified.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    for optional_flag in ("O_BINARY", "O_CLOEXEC", "O_NOFOLLOW"):
        flag_value = getattr(os, optional_flag, 0)
        if flag_value:
            flags |= flag_value
    for _ in range(100):
        candidate = parent / f".{target_name}.{secrets.token_hex(8)}.tmp"
        try:
            fd = os.open(candidate, flags, 0o666)
        except FileExistsError:
            continue
        return fd, candidate
    raise FileExistsError(
        f"could not create a unique temporary file in {parent}"
    )


def atomic_write_bytes(
    target: Path,
    data: bytes,
    *,
    verify: Optional[Callable[[], None]] = None,
) -> None:
    """Write *data* to *target* atomically, safe against symlinks and errors.

    A temporary file is created in the target's directory with O_EXCL and
    requested mode 0o666 (so the OS umask applies naturally to new files),
    written, flushed, fsynced, given the target's existing permissions (if
    any), and swapped in with ``os.replace``. ``verify`` is called right before
    the replace (to re-check for external modification). On any failure the
    temporary file is removed and the original target is left untouched.
    Symlinks are resolved first so the symlink itself is preserved and its
    target is updated.
    """
    real_target = resolve_symlink_target(target)
    parent = real_target.parent

    existing_mode: Optional[int]
    try:
        existing_info = real_target.stat()
    except FileNotFoundError:
        existing_info = None
        existing_mode = None
    else:
        if stat.S_ISDIR(existing_info.st_mode):
            raise IsADirectoryError(f"{real_target} is a directory")
        existing_mode = stat.S_IMODE(existing_info.st_mode)

    fd: Optional[int] = None
    temp_path: Optional[Path] = None
    try:
        fd, temp_path = _create_exclusive_temp_file(parent, real_target.name)
        with os.fdopen(fd, "wb") as handle:
            fd = None
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())

        if existing_mode is not None:
            os.chmod(temp_path, existing_mode)

        if verify is not None:
            # Re-check external modification as late as possible, after the
            # temp file is fully written but before the target is replaced.
            verify()

        os.replace(temp_path, real_target)
        temp_path = None

        if os.name == "posix":
            # Best effort directory sync so the rename itself is durable.
            try:
                dir_fd = os.open(str(parent), os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass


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
    # True when the saved file ends with a line terminator (or, for a new
    # unnamed buffer, no terminator has been recorded yet).
    final_newline: bool = False
    encoding: str = DEFAULT_ENCODING
    default_eol: str = "\n"
    # Metadata for the last loaded/saved representation. ``base_terminators``
    # is aligned with ``base_lines`` (the canonical text split on "\n").
    base_lines: list[str] = field(default_factory=lambda: [""])
    base_terminators: list[str] = field(default_factory=lambda: [""])
    preserve_final_newline: bool = False
    fingerprint: Optional[FileFingerprint] = None
    fingerprint_path: Optional[str] = None
    load_warning: str = ""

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
        encoding: Optional[str] = None,
        max_file_size: int = DEFAULT_MAX_FILE_SIZE,
        undo_levels: int = DEFAULT_UNDO_LEVELS,
        undo_max_chars: int = DEFAULT_UNDO_MAX_CHARS,
        create_ui: bool = True,
    ):
        self.mode = "NORMAL"
        self.message = f"PyVim {VERSION} — :help for commands"
        self.command_buffer = Buffer()
        self.search_pattern = ""
        self.search_forward = True
        self._search_reverse = False
        self.clean = clean

        self._default_encoding = normalize_encoding(encoding)
        self._max_file_size = max(0, int(max_file_size))
        self._large_file_warning_size = (
            max(1, self._max_file_size // 2)
            if self._max_file_size
            else 1_000_000
        )
        self._undo_levels = max(0, int(undo_levels))
        self._undo_max_chars = max(0, int(undo_max_chars))

        self.buffers: list[FileBuffer] = []
        self.current_index = 0
        self.undo_stacks: dict[int, list[HistoryEntry]] = {}
        self.redo_stacks: dict[int, list[HistoryEntry]] = {}
        self._last_snapshot: dict[int, str] = {}
        self._baseline_cursor: dict[int, int] = {}
        self._history_chars: dict[int, int] = {}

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

        self.app: Optional[Application] = None

        # Raw input accumulates here for a very short moment so a paste that
        # arrives in several reads can be treated as one atomic paste.
        self._pending_input_keys: list[KeyPress] = []
        self._pending_flush_handle: Optional[asyncio.TimerHandle] = None
        # State-based input-idle tracking (also used by regression tests):
        # busy stays True from an input send/read until every pending key has
        # been dispatched and processed on the application event loop.
        self._input_busy = False
        self._input_saw_activity = False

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

        seen_paths: set[str] = set()
        for item in paths:
            dedupe_key: Optional[str] = None
            if item:
                try:
                    dedupe_key = canonical_path_key(Path(item))
                except OSError:
                    dedupe_key = None
                if dedupe_key is not None and dedupe_key in seen_paths:
                    continue
            self._add_buffer(item)
            if dedupe_key is not None:
                seen_paths.add(dedupe_key)

        if not self.buffers:
            self._add_buffer("")

        if create_ui:
            self._build_ui()
        if self.current.load_warning:
            self.message = self.current.load_warning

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

    def _add_buffer(
        self, filename: str, *, encoding: Optional[str] = None
    ) -> FileBuffer:
        path = Path(filename).expanduser() if filename else None
        text = ""
        name = str(path) if path is not None else "[No Name]"
        final_newline = False
        effective_encoding = (
            normalize_encoding(encoding)
            if encoding is not None
            else self._default_encoding
        )
        default_eol = "\n"
        base_lines: list[str] = [""]
        base_terminators: list[str] = [""]
        preserve_final_newline = False
        fingerprint: Optional[FileFingerprint] = None
        fp_path: Optional[str] = None
        load_warning = ""

        if path is not None:
            fp_path = fingerprint_path_key(path)
            try:
                try:
                    raw, fingerprint, size = read_file_snapshot(
                        path, self._max_file_size
                    )
                except FileNotFoundError:
                    # The path does not exist yet: open a new empty buffer for
                    # it. A file created later on disk is detected at save time.
                    raw = None
                if raw is not None:
                    if size >= self._large_file_warning_size and size > 0:
                        load_warning = (
                            f"Warning: large file ({size} bytes); editing and "
                            "saving may be slow"
                        )
                    requested = encoding if encoding is not None else self._default_encoding
                    canonical_requested = normalize_encoding(requested)
                    if (
                        not _allows_nul_in_raw(canonical_requested)
                        and b"\x00" in raw
                    ):
                        raise _binary_error(path)
                    decoded, effective_encoding = decode_bytes(
                        raw, requested, path
                    )
                    if _looks_binary_text(decoded):
                        raise _binary_error(path)
                    text, terminators = split_line_terminators(decoded)
                    base_lines = text.split("\n")
                    if len(terminators) != len(base_lines):
                        # Defensive fallback: keep metadata aligned with text.
                        terminators = ["\n"] * (len(base_lines) - 1) + [""]
                    base_terminators = terminators
                    default_eol = dominant_eol(terminators)
                    final_newline = bool(terminators[-1])
                    preserve_final_newline = True
            except FileLoadError:
                raise
            except OSError as exc:
                raise FileLoadError(f"cannot open '{path}': {exc}") from exc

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

        entry = FileBuffer(
            path=path,
            text_area=area,
            saved_text=text,
            name=name,
            final_newline=final_newline,
            encoding=effective_encoding,
            default_eol=default_eol,
            base_lines=base_lines,
            base_terminators=base_terminators,
            preserve_final_newline=preserve_final_newline,
            fingerprint=fingerprint,
            fingerprint_path=fp_path,
            load_warning=load_warning,
        )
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
        self._baseline_cursor[key] = 0
        self._history_chars[key] = 0
        area.buffer.on_cursor_position_changed += (
            lambda _buf, _key=key: self._on_buffer_cursor_changed(_key, _buf)
        )
        return entry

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

    def _invalidate(self) -> None:
        app = self.app
        if app is not None:
            app.invalidate()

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

        self._invalidate()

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

    def _on_buffer_cursor_changed(self, key: int, buf: Buffer) -> None:
        """Track the cursor position while the buffer matches its baseline.

        Undo/redo entries store the cursor before and after a change. While
        the text is still at the last committed baseline (normal cursor
        movement, before typing), the current cursor is the "before" cursor
        for the next change. During an edit session the text already differs
        from the baseline, so the stored "before" cursor is kept.
        """
        if key in self._last_snapshot and self._last_snapshot[key] == buf.text:
            self._baseline_cursor[key] = buf.cursor_position

    @staticmethod
    def _history_cost(entry: HistoryEntry) -> int:
        return max(len(entry.before_text), len(entry.after_text))

    def _trim_history(self, key: int) -> None:
        """Enforce the per-buffer undo level and memory limits."""
        stack = self.undo_stacks[key]
        while stack and self._undo_levels <= 0:
            removed = stack.pop(0)
            self._history_chars[key] -= self._history_cost(removed)
        while stack and len(stack) > self._undo_levels:
            removed = stack.pop(0)
            self._history_chars[key] -= self._history_cost(removed)
        if self._undo_max_chars > 0:
            while stack and self._history_chars[key] > self._undo_max_chars:
                removed = stack.pop(0)
                self._history_chars[key] -= self._history_cost(removed)
            redo = self.redo_stacks[key]
            while redo and self._history_chars[key] > self._undo_max_chars:
                removed = redo.pop(0)
                self._history_chars[key] -= self._history_cost(removed)
        if self._history_chars.get(key, 0) < 0:
            self._history_chars[key] = 0

    def _clear_redo(self, key: int) -> None:
        redo = self.redo_stacks[key]
        for removed in redo:
            self._history_chars[key] -= self._history_cost(removed)
        redo.clear()

    def _push_undo(self, key: int, entry: HistoryEntry) -> None:
        self._clear_redo(key)
        self.undo_stacks[key].append(entry)
        self._history_chars[key] += self._history_cost(entry)
        self._trim_history(key)

    def _push_redo(self, key: int, entry: HistoryEntry) -> None:
        self.redo_stacks[key].append(entry)
        self._history_chars[key] += self._history_cost(entry)
        self._trim_history(key)

    def _forget_buffer_state(self, entry: FileBuffer) -> None:
        """Drop all undo/redo/history bookkeeping for a deleted buffer."""
        key = id(entry)
        self.undo_stacks.pop(key, None)
        self.redo_stacks.pop(key, None)
        self._last_snapshot.pop(key, None)
        self._baseline_cursor.pop(key, None)
        self._history_chars.pop(key, None)

    def _apply_history_text(self, text: str, cursor_position: int) -> None:
        """Apply an undo/redo state without creating a new history entry."""
        entry = self.current
        key = id(entry)
        area = entry.text_area
        cursor = max(0, min(cursor_position, len(text)))
        self._set_buffer_text(area.buffer, text, cursor)
        self._last_snapshot[key] = text
        self._baseline_cursor[key] = cursor

    def _snapshot(self) -> None:
        entry = self.current
        key = id(entry)
        now = entry.text_area.text
        previous = self._last_snapshot.get(key, now)

        if now != previous:
            before_cursor = self._baseline_cursor.get(key, 0)
            after_cursor = entry.text_area.buffer.cursor_position
            self._push_undo(
                key,
                HistoryEntry(previous, before_cursor, now, after_cursor),
            )
            self._last_snapshot[key] = now
            self._baseline_cursor[key] = after_cursor

    def _replace_text(self, value: str, *, record_undo: bool = False) -> None:
        entry = self.current
        key = id(entry)
        area = entry.text_area
        old = area.text
        cursor = area.buffer.cursor_position

        if record_undo and old != value:
            before_cursor = self._baseline_cursor.get(key, cursor)
            self._push_undo(
                key,
                HistoryEntry(old, before_cursor, value, cursor),
            )

        self._set_buffer_text(area.buffer, value, cursor)
        self._last_snapshot[key] = value
        self._baseline_cursor[key] = min(cursor, len(value))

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

        self._invalidate()

    def _replace_delete(self) -> None:
        buf = self.current.text_area.buffer
        buf.delete(1)
        self._replace_origin.clear()
        self._invalidate()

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
        self._invalidate()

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
        self._invalidate()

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
        self._invalidate()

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

    def _begin_input_sync(self) -> None:
        """Mark input as busy before a test harness sends keys."""
        self._input_busy = True
        self._input_saw_activity = False

    def _input_is_idle(self) -> bool:
        return (
            not self._input_busy
            and not self._pending_input_keys
            and self._pending_flush_handle is None
        )

    def _mark_input_idle_after_processing(self) -> None:
        if self._pending_input_keys or self._pending_flush_handle is not None:
            return
        if not self._input_saw_activity:
            return
        self._input_busy = False
        self._input_saw_activity = False

    def _install_paste_burst_detection(self) -> None:
        """Debounce raw input and turn long bursts into one paste event."""
        input_obj = self.app.input if self.app is not None else None
        if input_obj is None or getattr(input_obj, "_pyvim_paste_wrapped", False):
            return

        original_read_keys = input_obj.read_keys
        original_flush_keys = getattr(input_obj, "flush_keys", None)

        def read_keys() -> list[KeyPress]:
            keys = original_read_keys()
            if not keys:
                return keys
            self._input_busy = True
            self._input_saw_activity = True
            self._pending_input_keys.extend(keys)
            self._schedule_pending_input_flush()
            return []

        try:
            input_obj.read_keys = read_keys
            if original_flush_keys is not None:
                def flush_keys() -> list[KeyPress]:
                    keys = self._take_pending_input_keys()
                    flushed = original_flush_keys()
                    if flushed:
                        keys.extend(flushed)
                    if not keys:
                        return keys
                    self._input_busy = True
                    self._input_saw_activity = True
                    try:
                        loop = asyncio.get_running_loop()
                    except RuntimeError:
                        loop = None
                    if loop is not None:
                        # Mark idle only after prompt_toolkit has fed and
                        # processed the keys returned from this callback.
                        loop.call_soon(self._mark_input_idle_after_processing)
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
        app = self.app
        if not keys or app is None or not app.is_running:
            return
        keys = self._coalesce_paste_burst(keys)
        self._input_saw_activity = True
        processor = app.key_processor
        processor.feed_multiple(keys)
        processor.process_keys()
        self._mark_input_idle_after_processing()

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
        self._invalidate()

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
            self._invalidate()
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
        self._invalidate()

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
            self._invalidate()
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
            self._invalidate()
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
                self._invalidate()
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
                self._invalidate()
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
            self._invalidate()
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
            self._invalidate()
            return

        if key == "g":
            self._pending = "g"
            self._pending_count = count
            self.message = "g..."
            self._invalidate()
            return

        if key == "r":
            self._pending = "r"
            self._pending_count = count
            self.message = "Replace character: press a key"
            self._invalidate()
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
        entry = self.current
        key = id(entry)
        stack = self.undo_stacks[key]

        if not stack:
            self.message = "Already at oldest change"
            return

        if self.mode in ("VISUAL", "VISUAL LINE"):
            # Undoing from Visual mode leaves Visual mode and drops the
            # selection, so the restored cursor is not tied to a stale anchor.
            self._set_mode("NORMAL")
        self._clear_all_selections()

        history = stack.pop()
        self._history_chars[key] -= self._history_cost(history)

        # Keep the original entry so redo restores the cursor position from
        # right after the change (not wherever the cursor wandered before undo).
        self._push_redo(key, history)
        self._apply_history_text(history.before_text, history.before_cursor)
        self.message = "Undo"
        self._invalidate()

    def redo(self) -> None:
        entry = self.current
        key = id(entry)
        stack = self.redo_stacks[key]

        if not stack:
            self.message = "Already at newest change"
            return

        if self.mode in ("VISUAL", "VISUAL LINE"):
            self._set_mode("NORMAL")
        self._clear_all_selections()

        history = stack.pop()
        self._history_chars[key] -= self._history_cost(history)

        self.undo_stacks[key].append(history)
        self._history_chars[key] += self._history_cost(history)
        self._trim_history(key)
        self._apply_history_text(history.after_text, history.after_cursor)
        self.message = "Redo"
        self._invalidate()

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
            self._invalidate()
        else:
            self.message = f"Pattern not found: {pattern}"

    def _external_change_message(self, target_path: Path) -> str:
        return (
            f'"{target_path}" changed on disk since it was loaded or last '
            "saved; save cancelled. Use :w! to overwrite the disk file "
            "explicitly, or reopen it to load the new version"
        )

    def _verify_external_state(self, entry: FileBuffer, target_path: Path) -> None:
        """Raise ExternalChangeError when the target differs from metadata."""
        real_target = resolve_symlink_target(target_path)
        current = file_fingerprint(real_target)
        if entry.fingerprint is None:
            if current is not None:
                raise ExternalChangeError(
                    f'"{target_path}" was created on disk since the buffer was '
                    "opened; save cancelled. Use :w! to overwrite it explicitly"
                )
            return
        if current is None:
            raise ExternalChangeError(
                f'"{target_path}" was deleted, renamed, or replaced on disk '
                "since it was loaded or last saved; save cancelled. Use :w! "
                "to recreate/overwrite it explicitly"
            )
        if current != entry.fingerprint:
            raise ExternalChangeError(self._external_change_message(target_path))

    def _save_buffer(
        self,
        entry: FileBuffer,
        filename: Optional[str] = None,
        *,
        force: bool = False,
        quiet: bool = False,
    ) -> bool:
        target_path = Path(filename).expanduser() if filename else entry.path
        if target_path is None:
            self.message = "No file name. Use :w filename"
            return False

        buffer = entry.text_area
        text = buffer.text
        current_lines = text.split("\n")
        terminators = reconcile_terminators(
            entry.base_lines,
            entry.base_terminators,
            entry.default_eol,
            current_lines,
            preserve_final_newline=entry.preserve_final_newline,
            current_text=text,
        )
        serialized = "".join(
            line + term for line, term in zip(current_lines, terminators)
        )
        try:
            data = serialized.encode(entry.encoding, errors="strict")
        except (UnicodeEncodeError, LookupError) as exc:
            self.message = (
                f'Write error: cannot encode "{target_path}" as '
                f"{entry.encoding}: {exc}"
            )
            return False

        same_file = entry.path is not None and (
            fingerprint_path_key(entry.path)
            == fingerprint_path_key(target_path)
        )

        def verify() -> None:
            if same_file and not force:
                self._verify_external_state(entry, target_path)

        try:
            parent = target_path.parent
            if str(parent) not in ("", "."):
                parent.mkdir(parents=True, exist_ok=True)
            # Fail fast before writing a temporary file, then re-check right
            # before the atomic replace in case the file changed meanwhile.
            verify()
            atomic_write_bytes(
                target_path,
                data,
                verify=verify if same_file and not force else None,
            )
        except ExternalChangeError as exc:
            self.message = f"WARNING: {exc}"
            return False
        except OSError as exc:
            self.message = f"Write error: {exc}"
            return False

        real_target = resolve_symlink_target(target_path)
        entry.path = target_path
        entry.name = str(target_path)
        entry.text_area.lexer = self._make_lexer(target_path)
        entry.saved_text = text
        entry.base_lines = current_lines
        entry.base_terminators = terminators
        entry.default_eol = dominant_eol(terminators)
        entry.final_newline = bool(terminators and terminators[-1])
        entry.preserve_final_newline = True
        entry.fingerprint = file_fingerprint(real_target)
        entry.fingerprint_path = fingerprint_path_key(target_path)
        entry.load_warning = ""

        if not quiet:
            self.message = (
                f'"{target_path}" written ({eol_label(terminators)}, '
                f"{entry.encoding})"
            )
        return True

    def _save(
        self,
        filename: Optional[str] = None,
        *,
        force: bool = False,
        quiet: bool = False,
    ) -> bool:
        return self._save_buffer(
            self.current, filename, force=force, quiet=quiet
        )

    def _open_file(self, filename: str) -> None:
        filename = filename.strip()
        if not filename:
            self.message = "Usage: :e filename"
            return

        path = Path(filename).expanduser()

        try:
            wanted_key = canonical_path_key(path)
            for i, entry in enumerate(self.buffers):
                if (
                    entry.path is not None
                    and canonical_path_key(entry.path) == wanted_key
                ):
                    self._switch_buffer(i)
                    self.message = f"Buffer {i + 1}: {entry.name}"
                    return
        except OSError as exc:
            self.message = f"Open error: {exc}"
            return

        try:
            entry = self._add_buffer(filename)
        except FileLoadError as exc:
            self.message = str(exc)
            return

        self._switch_buffer(len(self.buffers) - 1)
        self.message = entry.load_warning or f"Opened {filename}"

    def _delete_buffer(self, index: int, *, force: bool = False) -> None:
        if not 0 <= index < len(self.buffers):
            self.message = "Invalid buffer number"
            return

        entry = self.buffers[index]
        if entry.modified and not force:
            self.message = (
                f'Buffer {index + 1} "{entry.name}" has unsaved changes. '
                "Use :bd! to discard them or write the buffer first"
            )
            return

        deleted_name = entry.name
        if entry is self.current:
            # Commit any pending Insert/Replace session text to history
            # before the buffer (and its history) is discarded.
            self._snapshot()

        self._clear_all_selections()
        self.buffers.pop(index)
        self._forget_buffer_state(entry)

        if not self.buffers:
            self._add_buffer("")
            self.current_index = 0
        elif index < self.current_index:
            self.current_index -= 1
        elif self.current_index >= len(self.buffers):
            self.current_index = len(self.buffers) - 1
        # Deleting the current buffer in the middle keeps current_index,
        # which now points at the next buffer.

        self.mode = "NORMAL"
        self._replace_origin.clear()
        self._refresh_layout()
        self.message = f'Buffer {index + 1} "{deleted_name}" deleted'

    def _write_all(self, *, force: bool = False) -> bool:
        targets = [entry for entry in self.buffers if entry.modified]
        if not targets:
            self.message = "No modified buffers to write"
            return True

        written = 0
        errors: list[str] = []
        for entry in targets:
            if self._save_buffer(entry, force=force, quiet=True):
                written += 1
            else:
                errors.append(self.message or f"failed: {entry.name}")
        if errors:
            self.message = (
                f"wall: wrote {written} buffer(s), "
                f"{len(errors)} failed: " + "; ".join(errors)
            )
            return False
        self.message = f"{written} buffer(s) written"
        return True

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

        elif command in ("qall", "qa", "quitall"):
            self._quit_editor(force=False)

        elif command in ("qall!", "qa!", "quitall!"):
            self._quit_editor(force=True)

        elif command in ("wall", "wa"):
            self._write_all(force=False)

        elif command in ("wall!", "wa!"):
            self._write_all(force=True)

        elif command in ("w", "write"):
            self._save()

        elif command in ("w!", "write!"):
            self._save(force=True)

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

        elif command.startswith(("w ", "write ")):
            self._save(command.split(maxsplit=1)[1].strip())

        elif command.startswith(("w! ", "write! ")):
            self._save(
                command.split(maxsplit=1)[1].strip(),
                force=True,
            )

        elif command == "e":
            self.message = "Usage: :e filename"

        elif command.startswith("e "):
            self._open_file(command[2:].strip())

        elif command in ("bn", "bnext"):
            self._switch_buffer(self.current_index + 1)

        elif command in ("bp", "bprev"):
            self._switch_buffer(self.current_index - 1)

        elif re.fullmatch(r"b(?:d(?:elete)?)(!)?(?:\s+\d+)?", command):
            match = re.fullmatch(r"b(?:d(?:elete)?)(!)?(?:\s+(\d+))?", command)
            force = bool(match and match.group(1))
            index = self.current_index
            if match and match.group(2):
                index = int(match.group(2)) - 1
            self._delete_buffer(index, force=force)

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
                ":w :w! :wall :q :qall :bd :bn :bp | :set all"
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
                f"maxfilesize={self._max_file_size} "
                f"undolevels={self._undo_levels} "
                f"undomaxchars={self._undo_max_chars} "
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

            if name in ("maxfilesize", "undolevels", "undomaxchars"):
                try:
                    number = (
                        parse_size(value)
                        if name == "maxfilesize"
                        else int(value)
                    )
                except ValueError:
                    return f"Invalid value for {name}: {value}"
                if number < 0:
                    return f"{name} must not be negative"
                if name == "maxfilesize":
                    self._max_file_size = number
                    self._large_file_warning_size = (
                        max(1, number // 2) if number else 1_000_000
                    )
                elif name == "undolevels":
                    self._undo_levels = number
                else:
                    self._undo_max_chars = number
                if name != "maxfilesize":
                    for key in list(self.undo_stacks):
                        self._trim_history(key)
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

        if name == "maxfilesize":
            return f"{name}={self._max_file_size}"
        if name == "undolevels":
            return f"{name}={self._undo_levels}"
        if name == "undomaxchars":
            return f"{name}={self._undo_max_chars}"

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
        self._invalidate()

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
        self._invalidate()

    def _quit_editor(self, force: bool = False) -> None:
        modified = [
            entry.name for entry in self.buffers if entry.modified
        ]

        if modified and not force:
            self.message = (
                f"Unsaved changes in {len(modified)} buffer(s). "
                "Use :qall! (or :q!) to discard, save them, or use :wall"
            )
            return

        self._exit_requested = True

        # Application.exit() is only valid while the application is running.
        app = self.app
        if app is not None and app.is_running:
            app.exit()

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
            self._invalidate()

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
            self._invalidate()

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
                    self._invalidate()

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

    def _cleanup_input_session(self) -> None:
        handle = self._pending_flush_handle
        self._pending_flush_handle = None
        if handle is not None:
            try:
                handle.cancel()
            except Exception:
                pass
        self._pending_input_keys.clear()
        self._input_busy = False
        self._input_saw_activity = False
        self._pending = None
        self._pending_count = 1
        self._pending_digits = ""
        self._auto_indent_state = None
        app = self.app
        if app is not None:
            try:
                app.key_processor.empty_queue()
            except Exception:
                pass

    def run(self) -> None:
        if self._exit_requested:
            return
        if self.app is None:
            self._build_ui()
        app = self.app
        assert app is not None
        self._install_paste_burst_detection()
        try:
            app.run()
        except (KeyboardInterrupt, EOFError):
            pass
        finally:
            self._cleanup_input_session()


def _encoding_type(value: str) -> str:
    try:
        return normalize_encoding(value)
    except FileLoadError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _size_type(value: str) -> int:
    try:
        return parse_size(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _nonnegative_int_type(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid integer: {value!r}") from exc
    if number < 0:
        raise argparse.ArgumentTypeError(f"must not be negative: {value!r}")
    return number


def _config_commands(path_text: str) -> list[tuple[int, str]]:
    """Read an Ex-command config file: one command per line.

    Blank lines and lines whose first non-blank character is a double quote
    are ignored. A leading colon is optional. The file is always UTF-8.
    """
    path = Path(path_text).expanduser()
    try:
        content = path.read_bytes().decode("utf-8", errors="strict")
    except OSError as exc:
        raise FileLoadError(f"cannot read config file '{path}': {exc}") from exc
    except UnicodeDecodeError as exc:
        raise FileLoadError(
            f"cannot decode config file '{path}' as UTF-8: {exc}"
        ) from exc

    commands: list[tuple[int, str]] = []
    for number, raw_line in enumerate(content.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith('"'):
            continue
        if line.startswith(":"):
            line = line[1:].strip()
        if line:
            commands.append((number, line))
    return commands


_CONFIG_ERROR_PREFIXES = (
    "Not an editor command",
    "Unknown option",
    "Invalid value",
    "Usage:",
    "No file name",
    "Pattern not found",
    "Empty search pattern",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pyvim",
        description=(
            "PyVim — a terminal-native mode-based text editor written in Python.\n"
            "Run without a filename to open an empty editing buffer.\n\n"
            "Files are opened strictly as UTF-8 (with optional UTF-8 BOM,\n"
            "preserved on save) unless --encoding is given. Invalid bytes,\n"
            "binary files, and files larger than --max-file-size are refused\n"
            "instead of being silently corrupted. Line endings (LF, CRLF, CR,\n"
            "mixed) and the presence/absence of a final newline are preserved.\n"
            "Saves are atomic (temp file + fsync + replace) and refuse to\n"
            "overwrite a file that changed on disk unless :w! is used."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  pyvim                         Open an empty editor
  pyvim main.py                 Open a file
  pyvim main.py notes.txt       Open multiple files as buffers
  pyvim --clean main.py         Start with default settings (ignores config)
  pyvim --no-autoindent main.py Start without auto-indent
  pyvim --encoding latin-1 f.txt  Open a non-UTF-8 file explicitly
  pyvim --max-file-size 2M f.txt  Lower/raise the 10 MiB large-file limit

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
  u / Ctrl+Z    Undo (restores cursor; one Insert/Replace session = one step)
  Ctrl+Y        Redo (restores cursor)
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
  Paste         Pasted text keeps its own indentation (auto-indent safe)
  Ctrl+S        Save
  Ctrl+N/P      Next/previous buffer

Ex commands:
  :w [FILE]     Write current buffer (atomic; creates missing parent dirs)
  :w! [FILE]    Force write, bypassing external-modification detection
  :wall, :wa    Write all modified buffers (:wall! forces)
  :q, :q!       Quit (refuses if any buffer is modified; ! discards)
  :qall, :qa    Quit after checking every buffer (:qall! discards all)
  :wq, :x       Write current buffer, then quit if all buffers are saved
  :e FILE       Open FILE as a buffer (or switch to it if already open)
  :bd, :bd!     Delete current buffer (:bd! discards unsaved changes)
  :bn, :bp      Next/previous buffer
  :ls, :buffers List buffers; :buffer N switch to buffer N
  :set number, :set nonumber, :set wrap, :set nowrap
  :set tabstop=8, :set shiftwidth=4, :set expandtab/noexpandtab
  :set autoindent/noautoindent, :set ignorecase/noignorecase
  :set maxfilesize=SIZE, :set undolevels=N, :set undomaxchars=N
  :set all, :s/old/new/, :%s/old/new/g, :{line}, :help

File integrity:
  Encoding: UTF-8 by default; a UTF-8 BOM is detected and preserved. Use
    --encoding ENCODING (any Python codec name) for other files. Decoding is
    strict: invalid bytes, binary data, and oversize files are never opened
    as editable text. Saving keeps the buffer's encoding (no silent change).
  Line endings: unchanged lines keep their original LF/CRLF/CR terminator
    (mixed files stay mixed); new/changed lines use the previous line's
    terminator (or the file's dominant EOL for the first line); a changed
    last line keeps the file's original final-newline status.
  External changes: each buffer fingerprints size+mtime+inode+sha256; :w
    cancels with a warning if the file was changed, replaced, deleted, or
    created on disk, and re-checks right before os.replace. Use :w! to force.
  Atomic save: temp file in the target directory, flush+fsync, preserve
    existing permissions, os.replace; symlinks are followed so the symlink
    stays and its target is updated; temp files are cleaned up on failure.

Undo/redo:
  Per-buffer history; undo/redo restore cursor positions; one Insert or
  Replace session (including a paste) is one step; a new change after undo
  clears the redo branch. Limits: undolevels (default 500) and undomaxchars
  (default 50000000) can be changed with :set.

Configuration:
  No config file is loaded automatically. --config PATH / -u FILE load an
  Ex-command file (UTF-8, one command per line, \'"\' comments); --clean
  ignores them. --noplugin is accepted for compatibility; PyVim has no
  plugin system. --cmd COMMAND runs an Ex command before the UI starts.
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
        help=(
            "start with default settings and ignore --config/-u "
            "(no config file is loaded automatically)"
        ),
    )
    parser.add_argument(
        "--no-autoindent",
        "-n-ai",
        "-na",
        action="store_true",
        help="start with auto-indent disabled (same as :set noautoindent)",
    )
    parser.add_argument(
        "--encoding",
        metavar="ENCODING",
        type=_encoding_type,
        default=None,
        help=(
            "encoding used to open files and save new buffers "
            "(default: utf-8; UTF-8 BOM is preserved)"
        ),
    )
    parser.add_argument(
        "--max-file-size",
        metavar="SIZE",
        type=_size_type,
        default=DEFAULT_MAX_FILE_SIZE,
        help=(
            "refuse to open files larger than SIZE bytes (K/M/G suffix "
            f"allowed; default {DEFAULT_MAX_FILE_SIZE})"
        ),
    )
    parser.add_argument(
        "--undo-levels",
        metavar="N",
        type=_nonnegative_int_type,
        default=DEFAULT_UNDO_LEVELS,
        help=f"maximum undo steps per buffer (default {DEFAULT_UNDO_LEVELS})",
    )
    parser.add_argument(
        "--undo-max-chars",
        metavar="N",
        type=_nonnegative_int_type,
        default=DEFAULT_UNDO_MAX_CHARS,
        help=(
            "approximate per-buffer undo memory budget in characters "
            f"(default {DEFAULT_UNDO_MAX_CHARS})"
        ),
    )
    parser.add_argument(
        "--noplugin",
        action="store_true",
        help="accepted for compatibility; PyVim has no plugin system",
    )
    parser.add_argument(
        "--config",
        metavar="PATH",
        help="load Ex commands from PATH at startup (ignored with --clean)",
    )
    parser.add_argument(
        "-u",
        metavar="FILE",
        dest="vimrc",
        help=(
            "alias for --config FILE; load Ex commands at startup "
            "(ignored with --clean)"
        ),
    )
    parser.add_argument(
        "--cmd",
        action="append",
        default=[],
        metavar="COMMAND",
        help="execute an editor command before entering the UI",
    )

    return parser


def _run_startup_config(
    editor: PyVim, config_path: str
) -> bool:
    """Execute config commands; return True if an exit was requested."""
    for number, command in _config_commands(config_path):
        editor._execute_command(command)
        if editor._exit_requested:
            return True
        if editor.message.startswith(_CONFIG_ERROR_PREFIXES):
            raise FileLoadError(
                f"config {config_path!r} line {number} "
                f"({command}): {editor.message}"
            )
    return False


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        editor = PyVim(
            args.files,
            clean=args.clean,
            autoindent=not args.no_autoindent,
            encoding=args.encoding,
            max_file_size=args.max_file_size,
            undo_levels=args.undo_levels,
            undo_max_chars=args.undo_max_chars,
            create_ui=False,
        )

        if not args.clean:
            config_paths = [
                path for path in (args.config, args.vimrc) if path
            ]
            for config_path in config_paths:
                if _run_startup_config(editor, config_path):
                    break

        if not editor._exit_requested:
            for command in args.cmd:
                editor._execute_command(command)
                if editor._exit_requested:
                    break

        # If startup commands requested exit, no UI/terminal I/O is created.
        editor.run()
        return 0

    except FileLoadError as exc:
        print(f"PyVim: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"PyVim: fatal error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
