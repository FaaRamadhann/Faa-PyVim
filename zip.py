#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Faa Ramadhan
"""zip.py - pack the Faa PyVim Magisk module into installable ZIPs.

The repository root is the Magisk module root (like Faa Magisk Python and
FaaDL), so module.prop, customize.sh, META-INF/, and system/ end up at the ZIP
root.

Two variants are produced:

* Built-in - bundles the private arm64 Python 3.14.7 runtime at
  system/lib64/faapyvim and does not need an external Python module.
* single   - ships no Python runtime and uses python3 from either
  Faa Magisk Python (faapython) or Faa Python3 (faapythn).

Output names:
    build/faapyvim_<version>_Built-in.zip
    build/faapyvim_<version>_single.zip

Usage:
    python zip.py                       # build both variants
    python zip.py --variant single      # build one variant
    python zip.py --no-version
    python zip.py --variant single -o faapyvim-test.zip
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
RUNTIME_NOTICE_PREFIX = "system/etc/pyvim/runtime/"
EXPECTED_ELF_MACHINE = 183  # EM_AARCH64

VARIANTS = {"builtin": "Built-in", "single": "single"}

DESCRIPTIONS = {
    "builtin": (
        "PyVim {version} varian Built-in: editor teks berbasis mode terminal. "
        "Python 3.14.7 arm64 + dependency dibundel; tidak perlu modul Python. "
        "Integritas file: EOL campuran dipertahankan, encoding ketat, simpan "
        "atomik, proteksi perubahan eksternal. Search Studio (:sr/:search-ui) "
        "untuk cari & ganti multiline literal, highlight match, dan Replace "
        "Current/All satu langkah undo. Konfigurasi startup dengan diagnostik "
        "terstruktur dan validasi opsi atomik."
    ),
    "single": (
        "PyVim {version} varian Single: editor teks berbasis mode terminal. "
        "Tanpa Python bundled; butuh Faa Magisk Python ATAU Faa Python3 "
        "(pasang salah satu saja). Integritas file: EOL campuran "
        "dipertahankan, encoding ketat, simpan atomik, proteksi perubahan "
        "eksternal. Search Studio (:sr/:search-ui) untuk cari & ganti "
        "multiline literal, highlight match, dan Replace Current/All satu "
        "langkah undo. Konfigurasi startup dengan diagnostik terstruktur dan "
        "validasi opsi atomik."
    ),
}

REQUIRED_BASE = [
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
] + [f"system/bin/{name}" for name in COMMANDS]

REQUIRED_BUILTIN = [
    "system/etc/pyvim/runtime/LICENSE-Magisk-Python.txt",
    "system/etc/pyvim/runtime/NOTICE.txt",
    RUNTIME_BIN,
    RUNTIME_PREFIX + "libpython3.14.so",
    RUNTIME_PREFIX + "lib/python3.14/os.py",
    RUNTIME_PREFIX + "lib/python3.14/encodings/__init__.py",
]

REQUIRED_DIRS_BUILTIN = [
    RUNTIME_PREFIX + "lib/python3.14",
    RUNTIME_PREFIX + "lib/python3.14/lib-dynload",
]

EXECUTABLES_BASE = {
    "customize.sh",
    "META-INF/com/google/android/update-binary",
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
    "standalone-pyvim.py",
}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".zip", ".whl"}

FORBIDDEN_SUFFIXES = {
    ".so", ".pyd", ".dll", ".dylib", ".a", ".o", ".exe", ".pyc", ".pyo",
}


def required_for(variant: str) -> list[str]:
    if variant == "builtin":
        return REQUIRED_BASE + REQUIRED_BUILTIN
    return list(REQUIRED_BASE)


def required_dirs_for(variant: str) -> list[str]:
    return REQUIRED_DIRS_BUILTIN if variant == "builtin" else []


def executables_for(variant: str) -> set[str]:
    if variant == "builtin":
        return EXECUTABLES_BASE | {RUNTIME_BIN}
    return set(EXECUTABLES_BASE)


def is_runtime_path(rel: str) -> bool:
    return rel == RUNTIME_BIN or rel.startswith(RUNTIME_PREFIX)


def under(rel: str, prefix: str) -> bool:
    base = prefix.rstrip("/")
    return rel == base or rel.startswith(prefix)


def variant_skip(rel: str, variant: str) -> bool:
    if variant != "single":
        return False
    return (
        rel == RUNTIME_BIN
        or under(rel, RUNTIME_PREFIX)
        or under(rel, RUNTIME_NOTICE_PREFIX)
        or rel == "system/lib64"
    )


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


def should_skip(
    path: pathlib.Path,
    module_dir: pathlib.Path,
    out_zip: pathlib.Path,
    variant: str,
) -> bool:
    if path.resolve() == out_zip:
        return True
    rel = path.relative_to(module_dir)
    if any(part.lower() in EXCLUDE_DIRS for part in rel.parts):
        return True
    rel_posix = rel.as_posix()
    if variant_skip(rel_posix, variant):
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


def validate_tree(module_dir: pathlib.Path, variant: str) -> None:
    if not module_dir.is_dir():
        sys.exit(f"Module dir tidak ditemukan: {module_dir}")

    missing = [name for name in required_for(variant) if not (module_dir / name).is_file()]
    if missing:
        sys.exit("File wajib hilang: " + ", ".join(missing))

    missing_dirs = [name for name in required_dirs_for(variant) if not (module_dir / name).is_dir()]
    if missing_dirs:
        sys.exit("Direktori runtime hilang: " + ", ".join(missing_dirs))

    if variant == "builtin":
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


def variant_prop(module_dir: pathlib.Path, variant: str) -> bytes:
    text = (module_dir / "module.prop").read_text(encoding="utf-8")
    version = read_version(module_dir)
    desc = DESCRIPTIONS[variant].format(version=version)
    text = re.sub(r"(?m)^description=.*$", lambda _: "description=" + desc, text)
    if not text.endswith("\n"):
        text += "\n"
    return text.encode("utf-8")


def zip_info_for(path: pathlib.Path, arcname: str, executables: set[str]) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(filename=arcname)
    info.create_system = 3  # Unix: supaya executable bit dihormati
    info.compress_type = zipfile.ZIP_DEFLATED
    if path.is_dir():
        info.filename += "/"
        info.external_attr = (0o755 << 16) | 0x10
    else:
        mode = 0o755 if arcname in executables else 0o644
        info.external_attr = mode << 16
    return info


def build(module_dir: pathlib.Path, out_zip: pathlib.Path, variant: str) -> pathlib.Path:
    validate_tree(module_dir, variant)
    out_zip = out_zip.resolve()
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    if out_zip.exists():
        out_zip.unlink()

    executables = executables_for(variant)
    prop_bytes = variant_prop(module_dir, variant)

    files = [
        path
        for path in sorted(module_dir.rglob("*"))
        if not should_skip(path, module_dir, out_zip, variant)
    ]

    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            arc = path.relative_to(module_dir).as_posix()
            info = zip_info_for(path, arc, executables)
            if path.is_dir():
                zf.writestr(info, b"")
            elif arc == "module.prop":
                zf.writestr(info, prop_bytes)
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
        for name in required_for(variant):
            if name not in names:
                sys.exit(f"ZIP cacat, hilang: {name}")
        for name in executables:
            info = zf.getinfo(name)
            if not ((info.external_attr >> 16) & 0o111):
                sys.exit(f"ZIP cacat, executable bit hilang: {name}")
        if variant == "single":
            leaked = [
                name
                for name in names
                if name == RUNTIME_BIN
                or name.startswith(RUNTIME_PREFIX)
                or name.startswith(RUNTIME_NOTICE_PREFIX)
            ]
            if leaked:
                sys.exit(f"ZIP single tidak boleh memuat runtime: {leaked[:5]}")

    return out_zip


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def output_for(
    outdir: pathlib.Path,
    version: str,
    variant: str,
    no_version: bool,
) -> pathlib.Path:
    label = VARIANTS[variant]
    stem = APP_NAME if no_version else f"{APP_NAME}_{version}"
    return outdir / f"{stem}_{label}.zip"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pack Faa PyVim menjadi ZIP Magisk.")
    parser.add_argument("path", nargs="?", default=".", help="Path module (default: folder script ini)")
    parser.add_argument(
        "--variant",
        choices=("all", "builtin", "single"),
        default="all",
        help="Varian yang dibangun (default: all)",
    )
    parser.add_argument("-o", "--output", default=None, help="Nama output di build/ (hanya satu varian)")
    parser.add_argument("--no-version", action="store_true", help="Nama output tanpa versi")
    args = parser.parse_args(argv)

    if args.output and args.variant == "all":
        parser.error("-o/--output hanya bisa dipakai bersama --variant builtin|single")

    module_dir = pathlib.Path(args.path).resolve()
    if args.path == ".":
        module_dir = ROOT

    outdir = module_dir / "build"
    outdir.mkdir(parents=True, exist_ok=True)
    version = read_version(module_dir)

    selected = ("builtin", "single") if args.variant == "all" else (args.variant,)
    for variant in selected:
        if args.output:
            out = pathlib.Path(args.output)
            out = out if out.is_absolute() else (outdir / out.name)
        else:
            out = output_for(outdir, version, variant, args.no_version)

        result = build(module_dir, out, variant)
        with zipfile.ZipFile(result) as zf:
            entry_count = len(zf.namelist())
        print(f"OK [{VARIANTS[variant]}]: {result}")
        print(f"size: {result.stat().st_size / 1048576:.2f} MB")
        print(f"sha256: {sha256(result)}")
        print(f"files: {entry_count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
