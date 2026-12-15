**English** | [Bahasa Indonesia](README.md)

# Faa PyVim

Magisk / KernelSU / APatch module for **PyVim v0.4.1**, a terminal-native
mode-based text editor written in Python.

Python 3.14.7 (arm64) and all dependencies are bundled in the **Built-in**
variant. The **Single** variant ships without Python and uses an external
Python module. There is no `pip install` at runtime in either variant.

## Variants

Starting with v0.4.1 the module ships as two packages. Pick **one**; both use
the `faapyvim` module id, so installing the other replaces it.

| Variant | ZIP | Contents |
| --- | --- | --- |
| **Built-in** | `faapyvim_0.4.1_Built-in.zip` | Python 3.14.7 (arm64) + dependencies bundled. No external Python module needed. |
| **Single** | `faapyvim_0.4.1_single.zip` | No Python. Requires an external Python module. |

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
  Insert/Replace, `autoindent` on `Enter`, plus `tabstop`, `shiftwidth`, and
  `expandtab` options.
- **Visual selection**: `v` (character) and `V` (line), then `y` to copy,
  `d`/`x` to cut, `c` to cut and enter Insert, `p` to paste over the
  selection, `o` to swap ends, and `>`/`<`/`J`/`~`.
- **Registers + clipboard**: `p`/`P` paste the register. On copy, PyVim also
  tries to send the text to the system clipboard through `pyperclip`; if that
  is unavailable, the internal register still works.
- **Bracketed paste**: pasted multiline text does not copy the previous line's
  indentation, `CRLF`/`CR` are normalized to `LF`, and auto-indent no longer
  stacks when pasting.
- **Replace mode**: `R` overwrites characters under the cursor;
  `Backspace` restores the original character, and `Delete`/`Tab`/paste work.
- **Undo/redo**: `u`, `Ctrl+Z`, `Ctrl+Y`, with count support.
- **Multiple buffers**: `:bn`, `:bp`, `:ls`, `:buffer N`, `Ctrl+N`, `Ctrl+P`.
- **Search**: `/` forward, `?` backward, `*`/`#` for the word under the cursor,
  `n`/`N`, and `ignorecase`.
- **Substitute**: `:s/old/new/` and `:%s/old/new/g`, including `ignorecase`.
- **Options**: `:set number`, `:set wrap`, `:set tabstop=8`,
  `:set shiftwidth=4`, `:set expandtab`, `:set autoindent`,
  `:set ignorecase`, `:set all`, and their `no...` forms.
- **Goto line**: `:{number}`, `gg`, `G`, or `{count}G`.
- **Always save LF**: `CRLF`/`CR` are normalized when writing, and non-empty
  files always end with one newline.
- **CLI**: `--clean`, `--cmd`, `--no-autoindent` (aliases `-n-ai`, `-na`),
  plus compatibility flags `--noplugin`, `--config PATH`, and `-u FILE`
  (configuration loading is not implemented).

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

1. Pick a ZIP: `faapyvim_0.4.1_Built-in.zip` or `faapyvim_0.4.1_single.zip`.
2. Install it from the Magisk / KernelSU / APatch app.
3. Reboot so `/system/bin` and `/system/lib64` mounts are active.
4. For Single, make sure one Python module (`faapython` or `faapythn`) is
   installed and **only one** is active.
5. Run `pyvim --version`.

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
build/faapyvim_0.4.1_Built-in.zip
build/faapyvim_0.4.1_single.zip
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
| `:w`, `:w file` | Write |
| `:q`, `:q!` | Quit / force quit |
| `:wq` | Write and quit |
| `:x` | Write if modified, then quit |
| `:e file` | Open file |
| `:bn`, `:bp` | Next/previous buffer |
| `:ls`, `:buffer N` | List/select buffer |
| `:set number`, `:set nonumber` | Show/hide line numbers |
| `:set wrap`, `:set nowrap` | Enable/disable wrapping |
| `:set tabstop=8` | Tab width |
| `:set shiftwidth=4` | Indent width |
| `:set expandtab`, `:set noexpandtab` | Spaces instead of tabs / real tabs |
| `:set autoindent`, `:set noautoindent` | Auto-indent on Enter |
| `:set ignorecase`, `:set noignorecase` | Case-insensitive search |
| `:set all` | Show every option |
| `:s/old/new/`, `:%s/old/new/g` | Substitute |
| `:{number}` | Jump to line |
| `:help` | Short help |

## Line endings

On save, PyVim normalizes `CRLF` and `CR` to `LF`, then writes raw UTF-8 bytes
without any OS newline translation. Non-empty files always end with one
newline, while a file containing only an empty line (`"\n"`) keeps that byte.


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

- Validated statically and with host Python 3.15.2; on-device execution was not
  possible because no Android device was attached via adb.
- Bundling the runtime adds about 30.5 MB uncompressed to the Built-in
  variant; its ZIP is about 11.2 MB.
- System clipboard support depends on the clipboard tool available on Android.
  If `pyperclip` fails, the copy still goes to the internal register and
  `p`/`P` still work.
- `/system` is read-only, so the launcher sets `PYTHONDONTWRITEBYTECODE=1`.
- `PYTHONNOUSERSITE=1` prevents user site-packages from overriding the bundled
  dependencies.
- The module does not modify Faa Magisk Python, FaaDL, or any ROM `vi`/`vim`.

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
| Device is x86_64 | Built-in is not supported (arm64 runtime); Single follows the external Python module. |
