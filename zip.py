#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Faa Ramadhan
"""zip.py - pack the Faa PyVim Magisk module into an installable ZIP.

The repository root is the Magisk module root (like Faa Magisk Python and
FaaDL), so module.prop, customize.sh, META-INF/, and system/ end up at the ZIP
root.

The module bundles the arm64 Python 3.14.7 runtime privately at
system/lib64/faapyvim, so it does not depend on the faapython module and does
not collide with it.

Usage:
    python zip.py
    python zip.py --no-version
    python zip.py -o faapyvim-test.zip
"""

from __future__ import annotations

import argparse
import hashlib
import pathlib
import re
import sys
import zipfile

APP_NAME = "faapyvim"
COMMANDS = ("pyvim", "pynvim", "pyvi")

ROOT = pathlib.Path(__file__).resolve().parent

RUNTIME_PREFIX = "system/lib64/faapyvim/"
RUNTIME_BIN = "system/bin/pyvim-python3.14"
EXPECTED_ELF_MACHINE = 183  # EM_AARCH64

REQUIRED = [
    "LICENSE",
    "module.prop",
    "customize.sh",
    "META-INF/com/google/android/update-binary",
    "META-INF/com/google/android/updater-script",
    "system/etc/pyvim/pyvim.py",
    "system/etc/pyvim/launcher.py",
    "system/etc/pyvim/vendor/prompt_toolkit/__init__.py",
    "system/etc/pyvim/vendor/pygments/__init__.py",
    "system/etc/pyvim/vendor/wcwidth/__init__.py",
    "system/etc/pyvim/vendor/pyperclip/__init__.py",
    "system/etc/pyvim/runtime/LICENSE-Magisk-Python.txt",
    "system/etc/pyvim/runtime/NOTICE.txt",
    RUNTIME_BIN,
    RUNTIME_PREFIX + "libpython3.14.so",
    RUNTIME_PREFIX + "lib/python3.14/os.py",
    RUNTIME_PREFIX + "lib/python3.14/encodings/__init__.py",
] + [f"system/bin/{name}" for name in COMMANDS]

REQUIRED_DIRS = [
    RUNTIME_PREFIX + "lib/python3.14",
    RUNTIME_PREFIX + "lib/python3.14/lib-dynload",
]

EXECUTABLES = {
    "customize.sh",
    "META-INF/com/google/android/update-binary",
    RUNTIME_BIN,
    *[f"system/bin/{name}" for name in COMMANDS],
}

EXCLUDE_DIRS = {".git", ".github", "build", "__pycache__", ".idea", ".vscode", "docs", "standalone"}
EXCLUDE_FILES = {
    ".DS_Store",
    "Thumbs.db",
    ".gitignore",
    ".gitattributes",
    ".nojekyll",
    "README.md",
    "README_EN.md",
    "requirements-vendor.txt",
    "zip.py",
    "standalone-pyvim.py"
}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".zip", ".whl"}

FORBIDDEN_SUFFIXES = {
    ".so", ".pyd", ".dll", ".dylib", ".a", ".o", ".exe", ".pyc", ".pyo",
}


def read_version(module_dir: pathlib.Path) -> str:
    prop = module_dir / "module.prop"
    try:
        text = prop.read_text(encoding="utf-8")
    except OSError:
        return "0.0.0"
    match = re.search(r"^version\s*=\s*(.+?)\s*$", text, re.M)
    if not match:
        return "0.0.0"
    return match.group(1).lstrip("v").strip() or "0.0.0"


def should_skip(path: pathlib.Path, module_dir: pathlib.Path, out_zip: pathlib.Path) -> bool:
    if path.resolve() == out_zip:
        return True
    rel = path.relative_to(module_dir)
    if any(part.lower() in EXCLUDE_DIRS for part in rel.parts):
        return True
    if path.is_file():
        if path.name in EXCLUDE_FILES:
            return True
        if path.suffix.lower() in EXCLUDE_SUFFIXES:
            return True
    return False


def check_lf(path: pathlib.Path) -> None:
    data = path.read_bytes()
    if b"\r\n" in data:
        sys.exit(f"File shell/script memakai CRLF, harus LF: {path}")


def check_pyvim_version(module_dir: pathlib.Path) -> None:
    module_version = read_version(module_dir)
    source = module_dir / "system" / "etc" / "pyvim" / "pyvim.py"
    match = re.search(
        r'^VERSION\s*=\s*["\']([^"\']+)["\']',
        source.read_text(encoding="utf-8"),
        re.M,
    )
    if not match:
        sys.exit("VERSION tidak ditemukan di system/etc/pyvim/pyvim.py")
    source_version = match.group(1)
    if source_version != module_version:
        sys.exit(
            "Versi tidak cocok: module.prop "
            f"{module_version} != pyvim.py {source_version}"
        )


def check_vendor_versions(module_dir: pathlib.Path) -> None:
    req = module_dir / "requirements-vendor.txt"
    if not req.is_file():
        sys.exit("requirements-vendor.txt tidak ditemukan")
    for raw in req.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "==" not in line:
            sys.exit(f"Baris requirements tidak valid: {raw!r}")
        name, expected = (part.strip() for part in line.split("==", 1))
        pkg = module_dir / "system" / "etc" / "pyvim" / "vendor" / name
        if not (pkg / "__init__.py").is_file():
            sys.exit(f"Vendor package hilang: {pkg.relative_to(module_dir)}")
        dist = module_dir / "system" / "etc" / "pyvim" / "vendor" / f"{name}-{expected}.dist-info"
        meta = dist / "METADATA"
        if not meta.is_file():
            sys.exit(f"Metadata vendor hilang: {meta.relative_to(module_dir)}")
        found = None
        for text in meta.read_text(encoding="utf-8", errors="replace").splitlines():
            if text.startswith("Version:"):
                found = text.split(":", 1)[1].strip()
                break
        if found != expected:
            sys.exit(f"Versi vendor {name} tidak cocok: {found!r} != {expected!r}")


def is_runtime_path(rel: str) -> bool:
    return rel == RUNTIME_BIN or rel.startswith(RUNTIME_PREFIX)


def validate_tree(module_dir: pathlib.Path) -> None:
    if not module_dir.is_dir():
        sys.exit(f"Module dir tidak ditemukan: {module_dir}")

    missing = [name for name in REQUIRED if not (module_dir / name).is_file()]
    if missing:
        sys.exit("File wajib hilang: " + ", ".join(missing))

    missing_dirs = [name for name in REQUIRED_DIRS if not (module_dir / name).is_dir()]
    if missing_dirs:
        sys.exit("Direktori runtime hilang: " + ", ".join(missing_dirs))

    data = (module_dir / RUNTIME_BIN).read_bytes()[:20]
    if data[:4] != b"\x7fELF":
        sys.exit(f"{RUNTIME_BIN} bukan binary ELF")
    machine = int.from_bytes(data[18:20], "little")
    if machine != EXPECTED_ELF_MACHINE:
        sys.exit(f"{RUNTIME_BIN} bukan aarch64 (e_machine={machine})")

    for name in (
        "customize.sh",
        "META-INF/com/google/android/update-binary",
        *(f"system/bin/{cmd}" for cmd in COMMANDS),
    ):
        check_lf(module_dir / name)

    check_vendor_versions(module_dir)
    check_pyvim_version(module_dir)

    for path in module_dir.rglob("*"):
        rel_path = path.relative_to(module_dir)
        rel = rel_path.as_posix()
        if any(part in EXCLUDE_DIRS for part in rel_path.parts):
            continue
        if path.is_symlink():
            sys.exit(f"Symlink tidak didukung di paket: {rel}")
        if path.is_file():
            low = rel.lower()
            runtime = is_runtime_path(rel)
            if path.suffix.lower() in FORBIDDEN_SUFFIXES and not runtime:
                sys.exit(f"File binary tidak boleh masuk modul: {rel}")
            if low.startswith(("system/lib/", "system/lib64/")) and not runtime:
                sys.exit(f"Library di luar runtime tidak boleh dibundel: {rel}")
            if low.startswith("system/bin/python"):
                sys.exit(f"Interpreter bare tidak boleh dibundel: {rel}")
            if "site-packages" in low and not runtime:
                sys.exit(f"site-packages tidak boleh dibundel: {rel}")
            if path.name.startswith("libpython") and not runtime:
                sys.exit(f"libpython di luar runtime tidak boleh dibundel: {rel}")

    if list(module_dir.rglob("__pycache__")):
        sys.exit("__pycache__ tidak boleh masuk paket")

    prop = (module_dir / "module.prop").read_text(encoding="utf-8")
    for key in ("id=", "name=", "version=", "versionCode=", "author=", "description="):
        if not re.search(rf"(?m)^{re.escape(key)}", prop):
            sys.exit(f"module.prop tidak memiliki {key}")


def zip_info_for(path: pathlib.Path, arcname: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(filename=arcname)
    info.create_system = 3  # Unix: supaya executable bit dihormati
    info.compress_type = zipfile.ZIP_DEFLATED
    if path.is_dir():
        info.filename += "/"
        info.external_attr = (0o755 << 16) | 0x10
    else:
        mode = 0o755 if arcname in EXECUTABLES else 0o644
        info.external_attr = mode << 16
    return info


def build(module_dir: pathlib.Path, out_zip: pathlib.Path) -> pathlib.Path:
    validate_tree(module_dir)
    out_zip = out_zip.resolve()
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    if out_zip.exists():
        out_zip.unlink()

    files = [
        path
        for path in sorted(module_dir.rglob("*"))
        if not should_skip(path, module_dir, out_zip)
    ]

    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            arc = path.relative_to(module_dir).as_posix()
            info = zip_info_for(path, arc)
            if path.is_dir():
                zf.writestr(info, b"")
            else:
                zf.writestr(info, path.read_bytes())

    with zipfile.ZipFile(out_zip) as zf:
        names = zf.namelist()
        bad = [name for name in names if "\\" in name]
        if bad:
            sys.exit(f"ZIP cacat, ada backslash: {bad[:5]}")
        for name in names:
            parts = name.rstrip("/").split("/")
            if name.startswith("/") or ".." in parts:
                sys.exit(f"ZIP cacat, path tidak aman: {name}")
            rel = name.rstrip("/")
            if rel.lower().endswith(tuple(FORBIDDEN_SUFFIXES)) and not is_runtime_path(rel):
                sys.exit(f"ZIP cacat, file binary terlarang: {name}")
        for name in REQUIRED:
            if name not in names:
                sys.exit(f"ZIP cacat, hilang: {name}")
        for name in EXECUTABLES:
            info = zf.getinfo(name)
            if not ((info.external_attr >> 16) & 0o111):
                sys.exit(f"ZIP cacat, executable bit hilang: {name}")

    return out_zip


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pack Faa PyVim menjadi ZIP Magisk.")
    parser.add_argument("path", nargs="?", default=".", help="Path module (default: folder script ini)")
    parser.add_argument("-o", "--output", default=None, help="Nama output di build/")
    parser.add_argument("--no-version", action="store_true", help="Nama output tanpa versi")
    args = parser.parse_args(argv)

    module_dir = pathlib.Path(args.path).resolve()
    if args.path == ".":
        module_dir = ROOT

    outdir = module_dir / "build"
    outdir.mkdir(parents=True, exist_ok=True)
    version = read_version(module_dir)
    if args.output:
        out = pathlib.Path(args.output)
        out = out if out.is_absolute() else (outdir / out.name)
    elif args.no_version:
        out = outdir / f"{APP_NAME}.zip"
    else:
        out = outdir / f"{APP_NAME}-v{version}.zip"

    result = build(module_dir, out)
    with zipfile.ZipFile(result) as zf:
        entry_count = len(zf.namelist())
    print(f"OK: {result}")
    print(f"size: {result.stat().st_size / 1048576:.2f} MB")
    print(f"sha256: {sha256(result)}")
    print(f"files: {entry_count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
