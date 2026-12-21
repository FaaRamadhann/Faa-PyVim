**English** | [Bahasa Indonesia](README.md)

# Faa PyVim

Magisk / KernelSU / APatch module for **PyVim v0.5.3**, a terminal-native
mode-based text editor written in Python.

Python 3.14.7 (arm64) and all dependencies are bundled in the **Built-in**
variant. The **Single** variant ships without Python and uses an external
Python module. There is no `pip install` at runtime in either variant.

Release 0.5.3 adds **Search Studio**: a bottom panel for literal multiline
search and replace opened with `:sr`/`:search-ui` (`:sr s` for search-only
mode, `:sr sr` for search & replace). The Find and Replace fields are
independent multiline inputs (`Ctrl+Enter` inserts a newline), every match is
highlighted including across lines, `F3`/`Shift+F3` move between matches with
wraparound, `Ctrl+R` replaces the current match and `Ctrl+Shift+R` replaces all
after confirmation — each is one undo step. This release also fixes `--cmd`
parsing for values starting with `-` such as `-1s/foo/bar/` (both `--cmd VALUE`
and `--cmd=VALUE`, preserving the order of repeated `--cmd`) and cleans up the
panel layout. All 0.5.2 features are preserved: startup config and `--cmd` run
against editor state before any UI is built, configuration errors include
path/line/command/reason, multi-token `:set` is validated before anything is
applied, `file_fingerprint()` reads through one descriptor with before/after
metadata checks, fingerprints include permission/owner/group metadata, and
paste inside Insert/Replace stays a single undo step. All 0.5.1 and 0.5.0
features are preserved too: fast EOL reconciliation for repetitive files, atomic
save without touching the process umask, single-descriptor loading with an
enforced size limit, headless `--cmd` without the non-TTY warning, file
integrity (strict decoding, UTF-8 BOM, per-line EOL, atomic save,
external-modification protection, symlinks), cursor-aware undo/redo, multiple
buffers, large-file/binary protection, and `--config`/`-u`.

## Variants

Starting with v0.4.1 the module ships as two packages. Pick **one**; both use
the `faapyvim` module id, so installing the other replaces it.

| Variant | ZIP | Contents |
| --- | --- | --- |
| **Built-in** | `faapyvim_0.5.3_Built-in.zip` | Python 3.14.7 (arm64) + dependencies bundled. No external Python module needed. |
| **Single** | `faapyvim_0.5.3_single.zip` | No Python. Requires an external Python module. |

The **Single** variant uses `python3` from one of these modules:

- [Faa Magisk Python](https://github.com/FaaRamadhann/Magisk-Python) (`faapython`)
- [Faa Python3](https://github.com/FaaRamadhann/Faa-Python) (`faapythn`)

> **Warning:** install **only one** Python module. Both provide
> `/system/bin/python3`, so installing both at the same time can conflict. The
> Single installer warns when it finds two Python modules or none at all.

The module provides three commands:

```text
pyvim
pynvim
pyvi
```

All three run the same `pyvim.py`. `pynvim` and `pyvi` simply forward their
arguments to `/system/bin/pyvim`.

`vi` and `vim` are intentionally **not** provided, so the ROM's binaries are
left untouched.

## Features

- **Full mode set**: `NORMAL`, `INSERT`, `REPLACE`, `VISUAL`, and
  `VISUAL LINE`.
- **Mode-based navigation**: `h/j/k/l`, `w/b/e`, `0/^/$`, `gg`/`G`, `Enter`, arrow
  keys, and counts such as `3w`, `2j`, or `3G`.
- **Editing**: `i`, `a`, `I`, `A`, `o`, `O`, `x`, `X`, `s`, `S`, `D`, `C`,
  `J`, `~`, `r{char}`, and `R`.
- **Vim operators**: `d`, `y`, `c`, `>`, `<` with motions (`dw`, `d$`, `dd`,
  `yy`, `cc`, `dgg`, `>j`, `<<`, and more).
- **Indentation**: `>>`/`<<`, `>`/`<` in Visual, `Tab`/`Shift+Tab` in
  Insert/Replace, `autoindent` on `Enter` (on by default; disable with
  `--no-autoindent`/`-n-ai`/`-na` or `:set noautoindent`), plus `tabstop`,
  `shiftwidth`, and `expandtab` options.
- **Visual selection**: `v` (character) and `V` (line), then `y` to copy,
  `d`/`x` to cut, `c` to cut and enter Insert, `p` to paste over the
  selection, `o` to swap ends, and `>`/`<`/`J`/`~`.
- **Registers + clipboard**: `p`/`P` paste the register. On copy, PyVim also
  tries to send the text to the system clipboard through `pyperclip`; if that
  is unavailable, the internal register still works.
- **Bracketed paste**: pasted multiline text does not copy the previous line's
  indentation, `CRLF`/`CR` are normalized to `LF`, and auto-indent no longer
  stacks when pasting. A large paste is a single undo step.
- **Replace mode**: `R` overwrites characters under the cursor;
  `Backspace` restores the original character, and `Delete`/`Tab`/paste work.
- **Undo/redo**: `u`, `Ctrl+Z`, `Ctrl+Y`, with count support. History is
  independent per buffer, stores cursor position before/after each change, and
  is bounded by `--undo-levels` / `--undo-max-chars`.
- **Multiple buffers**: `:e FILE`, `:bn`, `:bp`, `:ls`/`:buffers`,
  `:buffer N`, `:bd`/`:bd!`, `Ctrl+N`, `Ctrl+P`.
- **Search**: `/` forward, `?` backward, `*`/`#` for the word under the cursor,
  `n`/`N`, and `ignorecase`.
- **Search Studio**: `:sr`/`:search-ui` opens a bottom panel for literal
  multiline search & replace (`:sr s` search-only, `:sr sr` search & replace).
  The Find and Replace fields are independent multiline input buffers that never
  touch the editor buffer or its modified state; every match is highlighted
  including across newlines, the current match is distinguished, and
  `F3`/`Shift+F3` move between matches with wraparound. `Ctrl+R` replaces the
  current match and `Ctrl+Shift+R` replaces all after explicit confirmation;
  each is one undo step. `ignorecase` applies and the existing save pipeline
  preserves BOM, encoding, EOL, and final newline.
- **Substitute**: `:s/old/new/` and `:%s/old/new/g`, including `ignorecase`.
- **Options**: `:set number`, `:set wrap`, `:set tabstop=8`,
  `:set shiftwidth=4`, `:set expandtab`, `:set autoindent`,
  `:set ignorecase`, `:set all`, and their `no...` forms, plus `maxfilesize`,
  `undolevels`, `undomaxchars`.
- **Goto line**: `:{number}`, `gg`, `G`, or `{count}G`.
- **File integrity**: strict decoding, preserved UTF-8 BOM, preserved mixed EOL
  (LF/CRLF/CR) and final-newline state, atomic save, external-modification
  protection, symlink support, and byte-for-byte round-trip of empty files,
  `\n`-only files, and trailing blank lines.
- **Large-file/binary safety**: `--max-file-size` (default 10 MiB), loading
  through one descriptor with the size limit enforced during reading and
  before/after identity checks, a large-file warning, and binary rejection.
- **CLI**: `--clean`, `--cmd`, `--no-autoindent` (`-n-ai`, `-na`),
  `--encoding`, `--max-file-size`, `--undo-levels`, `--undo-max-chars`,
  `--config PATH`/`-u FILE`, `--noplugin` (no-op), `--help`, `--version`.
  `--cmd` accepts values starting with `-` (e.g. `--cmd '-1s/foo/bar/'` or
  `--cmd='-1s/foo/bar/'`), and repeated `--cmd` order is preserved. When
  `--cmd`/config requests exit before the UI, PyVim runs headless without
  terminal initialization and without the non-TTY warning.

## Bundled Python runtime (Built-in)

The **Built-in** variant includes Python. You do **not** need to install
[`FaaRamadhann/Magisk-Python`](https://github.com/FaaRamadhann/Magisk-Python)
first. The **Single** variant does not include this runtime; see Variants.

```text
Python 3.14.7 (CPython, arm64-v8a / AArch64)
  interpreter : /system/bin/pyvim-python3.14
  PYTHONHOME  : /system/lib64/faapyvim
                ├─ libpython3.14.so
                ├─ libssl_python.so, libcrypto_python.so, libsqlite3_python.so
                └─ lib/python3.14/  (stdlib + lib-dynload)
```

The runtime lives in a private `faapyvim` directory using the same pattern as
FaaDL (`/system/lib64/<app>` + private `PYTHONHOME`). Consequences:

- No `/system/bin/python3` symlink is created, so the module does not conflict
  with the `faapython` module if both are installed.
- Runtime files live only at `/system/bin/pyvim-python3.14` and
  `/system/lib64/faapyvim`; there is no bare `python*` interpreter in
  `/system/bin`.
- The bundled runtime (Built-in variant) is arm64-only. x86_64 devices are not
  supported by this release; Single follows the architecture of the external
  Python module.

The launcher sets `PYTHONHOME`, `LD_LIBRARY_PATH`, `PYTHONPATH`,
`PYTHONDONTWRITEBYTECODE=1`, and `PYTHONNOUSERSITE=1` before executing the
private interpreter. In the Single variant the launcher uses `python3` from the
external Python module and only adds `PYTHONPATH` to PyVim's `vendor` folder.

If the bundled interpreter or stdlib is missing, the launcher exits with code
`127` and prints:

```text
[PyVim] ERROR: runtime Python bundled tidak lengkap di /system/lib64/faapyvim.
[PyVim] Reinstall modul Faa PyVim varian Built-in, atau pakai varian Single.
```

## Install

1. Pick a ZIP: `faapyvim_0.5.3_Built-in.zip` or `faapyvim_0.5.3_single.zip`.
2. Install it from the Magisk / KernelSU / APatch app.
3. Reboot so `/system/bin` and `/system/lib64` mounts are active.
4. For Single, make sure one Python module (`faapython` or `faapythn`) is
   installed and **only one** is active.
5. Run `pyvim --version` to confirm the version is `0.5.3`.

The installer detects the variant: Built-in verifies the bundled runtime and
imports, while Single looks for Python modules, warns when it finds two or
none, then tests `python3` and PyVim. The expected result is
`OK: PyVim siap dipakai.`.

## Build

From the repository root:

```sh
python zip.py
```

Output (both variants):

```text
build/faapyvim_0.5.3_Built-in.zip
build/faapyvim_0.5.3_single.zip
```

The ZIP contains `module.prop` at its root (not inside a nested folder), and
executable files (launcher, plus the interpreter for Built-in) are stored with
executable permission.

Useful variants:

```sh
python zip.py --variant builtin     # Built-in only
python zip.py --variant single      # single only
python zip.py --no-version          # faapyvim_Built-in.zip, faapyvim_single.zip
python zip.py --variant single -o test.zip
```

`zip.py` validates before writing:

- all required files exist (runtime only for Built-in);
- the bundled interpreter is an AArch64 ELF (`e_machine=183`);
- vendored dependency versions match `requirements-vendor.txt`;
- `module.prop` version matches `VERSION` in `system/etc/pyvim/pyvim.py`;
- no `__pycache__` is included;
- no bare `python*` interpreter is installed into `/system/bin`;
- libraries only exist under `system/lib64/faapyvim/`;
- the single ZIP contains no Python runtime at all;
- shell scripts use LF, not CRLF;
- ZIP entry names use `/`, not `\`;
- `module.prop` is at the ZIP root;
- launchers (and the interpreter for Built-in) retain executable bits.

## Vendored dependencies

| Package | Version | License | Why |
| --- | --- | --- | --- |
| `prompt_toolkit` | 3.0.53 | BSD-3-Clause | TUI framework, visual mode, bracketed paste |
| `pygments` | 2.21.0 | BSD-2-Clause | Syntax highlighting |
| `wcwidth` | 0.2.14 | MIT | `prompt_toolkit` dependency |
| `pyperclip` | 1.11.0 | BSD-3-Clause | System clipboard sync (optional) |

All dependencies are pure Python. License files and metadata are retained under
`system/etc/pyvim/vendor/*.dist-info/`.

`wcwidth` is pinned to 0.2.14 because newer wheels for the 0.9.x line contain
platform-specific compiled extensions; 0.2.14 is the pure Python release
compatible with `prompt_toolkit`'s `wcwidth>=0.1.4` requirement.

Runtime licensing/attribution is in `system/etc/pyvim/runtime/NOTICE.txt` and
`system/etc/pyvim/runtime/LICENSE-Magisk-Python.txt`.

## Usage

```sh
pyvim                 # empty buffer
pyvim main.py         # open a file
pyvim a.py b.txt      # multiple buffers
pyvim --no-autoindent main.py     # start without auto-indent
pyvim --cmd 'set number' main.py  # run a command before the UI
pyvim input.txt --cmd '%s/old/new/g' --cmd w --cmd q   # headless
pyvim --cmd '-1s/foo/bar/' file.txt   # --cmd value starting with '-'
pyvim --config startup.exrc main.py
pynvim main.py        # alias
pyvi main.py          # alias
pyvim --help
pyvim --version
```

### Normal mode

| Key | Action |
| --- | --- |
| `h/j/k/l`, arrows | Move cursor |
| `w/b/e` | Word navigation |
| `0/^/$` | Line start / first non-blank / line end |
| `gg`, `G` | First / last line (`3G` goes to line 3) |
| `{count}` + motion | Repeat a motion, e.g. `3w`, `2j`, `5l` |
| `Enter` | Move down one line |
| `i/a/I/A/o/O` | Enter Insert mode (`o`/`O` auto-indent) |
| `x/X` | Delete character forward/backward |
| `s/S` | Delete character/line, then Insert |
| `D/C` | Delete to end of line / then Insert |
| `d/y/c` + motion | Delete/yank/change (`dw`, `d$`, `dd`, `yy`, `cc`, `dgg`) |
| `>`, `<` | Indent/outdent (`>>`, `<<`, `>j`, `<k`) |
| `J` | Join lines |
| `~` | Toggle character case |
| `r{char}` | Replace character without entering Insert |
| `R` | Enter Replace mode (Backspace restores the original character) |
| `u`, `Ctrl+Z` | Undo |
| `Ctrl+Y` | Redo |
| `p/P` | Paste register after/before cursor |
| `v/V` | Visual character/line |
| `:` | Command line |
| `/` | Search forward |
| `?` | Search backward |
| `*`/`#` | Search the word under the cursor forward/backward |
| `n/N` | Next/previous match |

### Insert/Replace mode

| Key | Action |
| --- | --- |
| `Tab` | Insert tab/spaces according to `tabstop` and `expandtab` |
| `Shift+Tab` | Outdent the current line |
| `Enter` | New line with auto-indent |
| `Ctrl+S` | Save |
| `Ctrl+N`/`Ctrl+P` | Next/previous buffer |
| Paste | Pasted indentation does not stack |

### Visual mode

| Key | Action |
| --- | --- |
| `y`, `Ctrl+C` | Copy selection to register + system clipboard |
| `d/x` | Cut selection |
| `c` | Cut selection and enter Insert |
| `p/P` | Replace selection with the register |
| `v` | Toggle visual character ↔ visual line |
| `o` | Swap selection ends |
| `>`, `<` | Indent/outdent selected lines |
| `J` | Join selected lines |
| `~` | Toggle case of the selection |
| `h/j/k/l`, `w/b/e`, `0/$`, `G` | Extend selection (with counts) |

### Ex commands

| Command | Action |
| --- | --- |
| `:w`, `:w file`, `:w! [file]` | Write (optionally force / to another file) |
| `:q`, `:q!` | Quit / force quit |
| `:qall`, `:qa`, `:qall!`, `:quitall` | Quit all buffers (checks unsaved changes) |
| `:wq` | Write and quit |
| `:x` | Write if modified, then quit |
| `:wall`, `:wa`, `:wall!` | Write every modified buffer |
| `:e file` | Open a file / switch to an existing buffer |
| `:bn`, `:bp` | Next/previous buffer |
| `:ls`, `:buffers`, `:buffer N` | List/select buffer |
| `:bd`, `:bd! [N]` | Delete buffer (refused when modified without `!`) |
| `:set number`, `:set nonumber` | Show/hide line numbers |
| `:set wrap`, `:set nowrap` | Enable/disable wrapping |
| `:set tabstop=8` | Tab width |
| `:set shiftwidth=4` | Indent width |
| `:set expandtab`, `:set noexpandtab` | Spaces instead of tabs / real tabs |
| `:set autoindent`, `:set noautoindent` | Auto-indent on Enter |
| `:set ignorecase`, `:set noignorecase` | Case-insensitive search |
| `:set maxfilesize=SIZE` | File size limit (0 = unlimited) |
| `:set undolevels=N`, `:set undomaxchars=N` | Per-buffer undo limits |
| `:set all` | Show every option |
| `:s/old/new/`, `:%s/old/new/g` | Substitute (literal, not regex) |
| `:sr [s\|sr]`, `:search-ui [s\|sr]` | Open Search Studio (search-only / search & replace) |
| `:{number}` | Jump to line |
| `:help` | Short help |

### Search Studio

`:sr` or `:search-ui` opens the bottom panel in search & replace mode;
`:sr s` opens search-only mode and `:sr sr` opens search & replace mode. The
`Find:` and `Replace:` fields are independent multiline inputs (`Ctrl+Enter`
inserts a newline) and do not modify the editor buffer until a replace is run.
Search is literal (no regex), non-overlapping, and can span newlines;
`:set ignorecase` applies.

| Key | Action |
| --- | --- |
| `Enter` | Run the search / refresh the preview |
| `Tab`/`Shift+Tab` | Switch Find ↔ Replace fields |
| `Ctrl+Enter` | Insert a newline in the Find/Replace field |
| `F3`/`Shift+F3` | Next/previous match (wraparound) |
| `Ctrl+R` | Replace Current (one undo step) |
| `Ctrl+Shift+R` | Replace All with `[Y]`/`[N]`/`Esc` confirmation (one undo step) |
| `Esc` | Close the panel (or cancel a pending confirmation) |

## Command-line options

| Option | Action |
| --- | --- |
| `FILE ...` | Open one or more files as buffers (duplicates are opened once) |
| `-v`, `--version` | Print `pyvim 0.5.3` and exit |
| `--clean` | Start with default settings; ignore `--config`/`-u` |
| `--no-autoindent`, `-n-ai`, `-na` | Start with auto-indent disabled |
| `--encoding ENCODING` | Encoding for open/save (default `utf-8`, UTF-8 BOM preserved) |
| `--max-file-size SIZE` | Refuse files larger than SIZE bytes (default 10 MiB; `K`/`M`/`G`; `0` = unlimited) |
| `--undo-levels N` | Maximum undo steps per buffer (default 500; `0` disables) |
| `--undo-max-chars N` | Per-buffer undo memory budget in characters (default 50,000,000) |
| `--config PATH`, `-u FILE` | Load an Ex-command file at startup (UTF-8, one command per line, `"` comment, optional `:`); failures report the line number and exit 1 |
| `--cmd COMMAND` | Execute an Ex command before entering the UI (repeatable; values starting with `-` such as `-1s/foo/bar/` are accepted as both `--cmd VALUE` and `--cmd=VALUE`) |
| `--noplugin` | Accepted for compatibility; no plugin system |

Invalid arguments, unknown encodings, or malformed sizes exit with code 2.
Startup file/config errors print `PyVim: ...` to stderr and exit with code 1
before the UI.

## File integrity

### Encoding

- Files are decoded **strictly**. Invalid bytes are never replaced with
  `U+FFFD`, and binary data is never silently loaded as text.
- Default encoding is UTF-8. A UTF-8 BOM is detected automatically and
  preserved on save (`utf-8-sig`). Any other encoding (including BOM-less
  UTF-16 or legacy code pages) must be selected explicitly with
  `--encoding ENCODING`; PyVim never guesses.
- On a decode failure the file is not added as a writable buffer. PyVim prints
  an error with the byte offset and encoding and shows how to reopen, e.g.
  `pyvim --encoding latin-1 'file.txt'`. Existing buffers are untouched when
  `:e FILE` fails.
- Saving uses the buffer's encoding (UTF-8 BOM files keep their BOM; latin-1
  files stay latin-1). Encoding is never silently changed on save. If text
  cannot be encoded, the save fails and the file on disk is left untouched.

### Line endings and final newline

- LF, CRLF, CR, and mixed line endings are preserved. Internally the editor
  buffer uses `\n`; on-disk terminators are stored as per-line metadata.
- **Unchanged lines keep their original terminator**, including in mixed-EOL
  files and when lines move or are duplicated. A line that had no terminator
  because it was the last line gets the previous line's terminator (or the
  file's dominant EOL) if it stops being last.
- **New or changed lines** take the terminator of the previous line in the
  current buffer; the first line uses the file's dominant EOL (first seen EOL
  wins ties, default `\n`).
- **Final newline** presence/absence is preserved. A changed last line keeps
  the file's original final-newline status. If a line is appended after the
  original last line, the new last line uses the previous line's terminator
  (or the dominant EOL).
- Existing files round-trip byte-for-byte when unmodified. New unnamed buffers
  write non-empty text with a final `\n`; an empty buffer writes an empty file.
- Empty files, newline-only files (`\n`), and trailing blank lines (`a\n\n`)
  round-trip exactly.
- **Reconciliation algorithm (0.5.1)**: a patience-diff style matcher: common
  prefix/suffix, then unique anchor lines via longest increasing subsequence,
  recursively splitting gaps, with a bounded-depth linear greedy fallback for
  regions without unique anchors (e.g. thousands of identical/blank lines). It
  replaces `difflib.SequenceMatcher`, which was quadratic on repetitive input.
  Unchanged lines keep their exact terminators; duplicate/moved lines follow a
  deterministic policy (in-order unique anchors first, then in-order greedy
  occurrences, then the first unused baseline occurrence of the same text).

### Atomic save

`:w [FILE]` / `:w! [FILE]` write atomically:

1. A temporary file (`.NAME.<random>.tmp`) is created in the target directory
   with `os.open(..., O_WRONLY | O_CREAT | O_EXCL, 0o666)` (plus platform
   flags such as `O_BINARY`/`O_CLOEXEC`/`O_NOFOLLOW` where available). `O_EXCL`
   never clobbers an existing file; requested mode `0o666` lets the OS apply
   the current umask naturally. The global process umask is never read or
   modified.
2. All encoded bytes are written, flushed, and `fsync()`ed.
3. Existing file permissions are copied to the temp file before replacement;
   on POSIX the existing ownership is preserved best-effort before permissions
   are applied. New files keep the mode the kernel granted from `0o666` under
   the active umask (Windows has no POSIX permission bits/umask).
4. Before replacement, the external-modification check is re-run (see below).
5. `os.replace()` swaps the temp file into place; POSIX also best-effort syncs
   the parent directory. On Windows the replace uses the platform's atomic file
   replace semantics. The buffer fingerprint is taken from the temp file that
   was actually installed, not recomputed from the path after replacement.

On any failure (permission error, disk full, missing/non-directory parent,
failed `fsync`, failed `os.replace`, external modification) the temporary file
is removed, the original target is left unchanged, and the buffer stays marked
modified. Saving to a nested path creates missing parent directories (a
documented difference from Vim).

**Symlinks:** saving through a symlink resolves the symlink and replaces the
real target file in its own directory, so the symlink stays and keeps pointing
to the updated target.

### External modification detection

Each loaded/saved file is fingerprinted with size, `mtime_ns`, inode/device
(where available), permission bits, owner/group (where available), and a SHA-256
content hash. `file_fingerprint()` opens the file once, reads bytes through the
same descriptor, compares `fstat()` before and after hashing, then verifies the
path still identifies the same file; any inconsistency returns `None` instead of
a torn snapshot. Before `:w` writes a temp file and again immediately before
`os.replace`, PyVim checks the target:

- Content/size/mtime/metadata (including permissions/owner) changed → save is
  cancelled with a warning naming the file; the disk file is not touched and
  the buffer stays modified.
- File deleted, renamed, or replaced → save is cancelled.
- A buffer for a not-yet-existing path finds a file created on disk → save is
  cancelled.

`:w!` explicitly forces the write and bypasses the check. `:wq`, `:x`, `:wall`,
and `:qall` never imply force: `:wq` does not quit if the write is cancelled,
and `:wall!` / `:bd!` / `:qall!` require typing `!` explicitly. `:wall` reports
per-buffer failures and keeps going.

## Undo and redo

- History is independent per buffer and stores the buffer text plus cursor
  position before and after each change. `u` / `Ctrl+Z` restore the cursor
  position before the change; `Ctrl+Y` (redo) restores the cursor position
  after the change.
- One Insert or Replace session is one undo step (Enter, Tab, auto-indent, and
  a bracketed/raw paste inside that session are grouped). Visual-change and
  line operators are one step each. A large paste is a single undo step.
- A new change after undo clears the redo branch. Undo/redo leave Visual mode
  and clear selections instead of leaving stale anchors.
- Limits are configurable with `--undo-levels` / `--undo-max-chars` or
  `:set undolevels=N` / `:set undomaxchars=N`; the oldest entries are dropped
  first when a limit is exceeded.
- History is snapshot-based (full text per step), chosen over a delta engine
  because it is simpler and safe for all existing operations; the memory
  budget bounds it.

## Large files and binary safety

- Files larger than `--max-file-size` (default 10 MiB) are refused before being
  loaded into a writable buffer; the limit can be raised per run or
  interactively with `:set maxfilesize=SIZE`.
- **Single-descriptor snapshot (0.5.1, tightened in 0.5.2):** each file is
  opened once, metadata is obtained with `fstat` on that descriptor, and bytes
  are read through the same descriptor. When a limit is active, at most
  `maxfilesize + 1` bytes are requested; detecting the extra byte refuses the
  file immediately. After reading, `fstat` and the path are checked again so
  in-place mutation, truncation, or replacement during loading is rejected
  instead of producing a mixed buffer or fingerprint. The fingerprint is
  computed from the exact stat metadata (including permission/owner/group) and
  bytes read, with `fstat` before and after hashing;
  `--max-file-size 0`/`:set maxfilesize=0` means unlimited.
- Files at or above half the limit (or 1,000,000 bytes when unlimited) still
  open but show a "Warning: large file" message; saving keeps full integrity.
- A file containing NUL bytes (for non-UTF-16/32 encodings) or disallowed C0
  control characters / DEL after decoding is rejected as binary and is not
  opened as source text. Invalid UTF-8 binaries are rejected by strict decoding.
  Rejected files are never modified.

## Configuration and headless mode

- PyVim never auto-loads a config file.
- `--config PATH` / `-u FILE` load an Ex-command file: UTF-8, one command per
  line, blank lines ignored, `"` at the first non-blank character starts a
  comment, an optional leading `:` is accepted. Valid Ex commands (`set`, `:w`,
  etc.) execute in order on startup; a bad or failing command aborts startup
  with a structured diagnostic
  `config "<path>" line N (<command>): <reason>` and exit 1. Multi-token
  `:set` commands such as `set number tabstop=99` are validated in full first,
  so a failure applies no partial state. Nonfatal warnings (e.g. `:!`) do not
  abort startup.
- `--clean` ignores `--config`/`-u` (even if the file is missing).
- `--cmd COMMAND` runs additional Ex commands after config and before the UI;
  failures are reported as `--cmd '<command>': <reason>` with exit 1.
- **Headless startup (0.5.1, tightened in 0.5.2):** startup commands/config run
  directly against editor state before UI objects exist, so options such as
  `set number`/`set nonumber` and `set wrap` work without a terminal. If
  startup commands/config request exit before the interactive UI is needed (for
  example `pyvim input.txt --cmd '%s/old/new/g' --cmd w --cmd q`), PyVim does
  not construct the interactive prompt_toolkit application, so no non-TTY
  warning or terminal initialization is emitted. Interactive sessions still
  create the full UI and report real terminal/runtime errors normally.
- There is no plugin system; `--noplugin` is accepted for CLI compatibility and
  documented as a no-op.

## License

Faa PyVim code is licensed under the **GNU General Public License v3.0 or
later (GPL-3.0-or-later)**. The full text is in [`LICENSE`](LICENSE).

Third-party components keep their own licenses:

| Component | License |
| --- | --- |
| CPython 3.14.7 | PSF License |
| prompt_toolkit | BSD-3-Clause |
| Pygments | BSD-2-Clause |
| wcwidth | MIT |
| pyperclip | BSD-3-Clause |
| Faa Magisk Python (packaging/wrapper) | MIT |

Full notices are in `system/etc/pyvim/runtime/NOTICE.txt`,
`system/etc/pyvim/runtime/LICENSE-Magisk-Python.txt`, and
`system/etc/pyvim/vendor/*.dist-info/`.

## Notes

- The v0.5.3 regression suite (250 tests) was validated on a Windows host with
  Python 3.15.2: 249 passed, 1 skipped (POSIX mode-bit assertion). Source
  compilation, `--version`, `--help`, `--cmd` (including values starting with
  `-` and repeated `--cmd` order), and the Search Studio layout were also
  checked via subprocesses on an arm64 Android device (Python 3.15.3, using
  `launcher.py` and the bundled vendor tree). In addition, zip.py validates the
  structure of both ZIP variants.
- POSIX mode-bit assertions (umask 077/022, file permissions) are guarded by
  `os.name == "posix"`; they are skipped on the Windows host. On Windows the
  tests still verify bytes, that the file is created, and that `os.umask` is
  never called by the save path.
- Bundling the runtime adds about 30.5 MB uncompressed to the Built-in
  variant; its ZIP is about 11.2 MB.
- System clipboard support depends on the clipboard tool available on Android.
  If `pyperclip` fails, the copy still goes to the internal register and
  `p`/`P` still work.
- `/system` is read-only, so the launcher sets `PYTHONDONTWRITEBYTECODE=1`.
- `PYTHONNOUSERSITE=1` prevents user site-packages from overriding the bundled
  dependencies.
- The module does not modify Faa Magisk Python, FaaDL, or any ROM `vi`/`vim`.

## Known limitations

- Single window/buffer view; no splits, tabs, or file tree.
- No plugin system, mappings, abbreviations, or macros.
- Config files are simple Ex-command lists; they are never auto-loaded and
  there is no per-project config discovery.
- `:!` shell commands remain disabled. Substitute is literal (no regex or
  escaped delimiters). No `:e!` reload command; reopen the file to reload.
- Search Studio performs literal non-overlapping search (no regex) and only
  replaces in the active buffer; the panel closes automatically when the active
  buffer changes.
- External modification detection runs at load/save time (no filesystem
  watcher) and is conservative: even an mtime-only change cancels `:w` until
  `:w!`. A tiny TOCTOU window remains between the final check and `os.replace`;
  PyVim does not use advisory file locking.
- Loading uses one descriptor with before/after identity checks, which detects
  mutation, truncation, and replacement on POSIX and in-place writes on
  Windows. On Windows, replacing a path while it is open can fail with
  `PermissionError` in the external mutator instead of being observed by
  PyVim; this cannot corrupt the buffer or fingerprint.
- Atomic save preserves permissions; on POSIX ownership is preserved only
  best-effort before chmod (it can fail without sufficient privileges). ACLs,
  xattrs, and hard-link identity are not preserved (the replaced inode is new).
  On Windows explicit ownership/ACL of the old file is not copied and POSIX
  permission/umask checks do not apply. Windows has no portable parent-directory
  fsync after `os.replace`; NTFS atomic replacement is used, but durability
  across sudden power loss is not claimed.
- A decode/binary/size failure for any CLI file aborts startup with exit 1
  rather than skipping that file; interactive `:e FILE` failures leave the
  current buffers open and show the error in the message line.
- `--encoding` is a single setting for the whole invocation; per-buffer
  encoding changes are not supported in the UI.
- Undo history stores full text snapshots and is bounded by level/character
  limits; the memory budget is a logical character count derived from
  `max(len(before), len(after))`, not actual Python object overhead. Very large
  edits can evict older history earlier than expected, and real memory use can
  exceed the logical budget.
- Binary detection is heuristic (NUL/control bytes + strict decoding): a
  binary file that happens to be valid UTF-8 with only printable characters
  could still be opened, and text containing raw ANSI escape characters is
  rejected as binary. The large-file warning is advisory; the hard limit is
  enforced at open/load time.
- EOL reconciliation is bounded in practice (linear for repeated/blank lines,
  patience-style recursion elsewhere) but still uses full per-buffer line
  lists and text snapshots in memory, as does undo history.
- Saving to a nested path creates missing parent directories automatically,
  unlike Vim's default refusal.
- Syntax highlighting depends on Pygments lexers; clipboard integration needs
  optional `pyperclip`.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `[PyVim] ERROR: runtime Python bundled tidak lengkap` | Reinstall the Built-in ZIP; the runtime tree is partial. |
| `[PyVim] ERROR: Python tidak ditemukan` (Single variant) | Install Faa Magisk Python or Faa Python3 (one of them), reboot, then run again. |
| Installer warns that two Python modules are present | Disable or remove one; both provide `/system/bin/python3`. |
| `[PyVim] ERROR: dependency bundled ... tidak ditemukan` | Reinstall the ZIP; the vendor tree is incomplete. |
| `pyvim: not found` | Reboot after installing the module; check `ls -l /system/bin/pyvim`. |
| Copy works but the system clipboard is empty | Normal on some devices; use `p`/`P` from the internal register. |
| Editor opens but keys do not work | Use a real terminal/TTY (`adb shell`, terminal emulator, or a root shell). |
| `cannot open '...': file is too large` | Raise `--max-file-size SIZE` or `:set maxfilesize=SIZE`. |
| `cannot open '...': file changed or was replaced while being loaded` | File was modified by another process while loading; try opening it again. |
| `WARNING: "..." changed on disk ... save cancelled` on `:w` | Reload, or force with `:w!` if you are sure. |
| Device is x86_64 | Built-in is not supported (arm64 runtime); Single follows the external Python module. |
