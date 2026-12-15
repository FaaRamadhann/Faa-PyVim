#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Faa Ramadhan
"""Faa PyVim bootstrap.

Validates the available Python runtime and the vendored pure-Python
dependencies before handing control to pyvim.py.

Built-in ships a private CPython runtime. Single uses the python3 provided by
an external Python module (Faa Magisk Python or Faa Python3). The shell
launcher already checks the runtime and the vendor folders; this bootstrap
turns an incompatible/partial setup into a clear PyVim error instead of an
unrelated traceback or a misleading pip suggestion.
"""

from __future__ import annotations

import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(HERE, "vendor")

# Keep imports deterministic and use the dependencies shipped in this module.
sys.path.insert(0, VENDOR)
sys.path.insert(0, HERE)

if sys.version_info < (3, 10):
    print(
        "[PyVim] ERROR: Python 3.10+ is required.\n"
        "[PyVim] Varian Built-in: reinstall modul Faa PyVim.\n"
        "[PyVim] Varian Single: pasang Faa Magisk Python atau Faa Python3 "
        "(pilih salah satu), lalu reboot.",
        file=sys.stderr,
    )
    raise SystemExit(127)

try:
    import prompt_toolkit  # noqa: F401
    import pygments  # noqa: F401
    import wcwidth  # noqa: F401
    import pyperclip  # noqa: F401
except Exception as exc:  # pragma: no cover - device-side diagnostic
    print(
        "[PyVim] ERROR: bundled dependency gagal di-import: "
        f"{type(exc).__name__}: {exc}\n"
        "[PyVim] Reinstall modul Faa PyVim; folder vendor tidak lengkap.",
        file=sys.stderr,
    )
    raise SystemExit(127)

runpy.run_path(os.path.join(HERE, "pyvim.py"), run_name="__main__")
