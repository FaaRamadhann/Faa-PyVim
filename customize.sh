#!/system/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Faa Ramadhan
# customize.sh - Faa PyVim (Magisk / KernelSU / APatch)
#
# Python 3.14.7 (arm64) DIBUNDEL di modul ini dengan pola yang sama seperti
# FaaDL: interpreter privat + PYTHONHOME privat, sehingga tidak bentrok dengan
# modul Faa Magisk Python (faapython) bila keduanya terpasang.

SKIPUNZIP=0

if [ -z "$MODPATH" ]; then
  MODPATH="/data/adb/modules/faapyvim"
fi

if ! command -v ui_print >/dev/null 2>&1; then
  ui_print() { echo "$1"; }
fi

MODVER="0.4.1"
if [ -f "$MODPATH/module.prop" ]; then
  MODVER=$(grep "^version=" "$MODPATH/module.prop" 2>/dev/null | cut -d= -f2)
  [ -z "$MODVER" ] && MODVER="0.4.1"
fi

ui_print " "
ui_print "   =========================================="
ui_print "      Faa PyVim v$MODVER"
ui_print "      editor teks berbasis mode terminal"
ui_print "      Python 3.14.7 (arm64) bundled"
ui_print "      by Faa Ramadhan"
ui_print "   =========================================="
ui_print " "

ui_print "- Mengatur izin (permission)..."
if command -v set_perm_recursive >/dev/null 2>&1; then
  set_perm_recursive "$MODPATH" 0 0 0755 0644
  set_perm_recursive "$MODPATH/system/bin" 0 0 0755 0755
  set_perm_recursive "$MODPATH/system/etc/pyvim" 0 0 0755 0644
  set_perm_recursive "$MODPATH/system/lib64" 0 0 0755 0644
fi

for b in pyvim pynvim pyvi pyvim-python3.14; do
  [ -f "$MODPATH/system/bin/$b" ] && chmod 0755 "$MODPATH/system/bin/$b" 2>/dev/null
done
[ -f "$MODPATH/customize.sh" ] && chmod 0755 "$MODPATH/customize.sh" 2>/dev/null
[ -f "$MODPATH/META-INF/com/google/android/update-binary" ] && \
  chmod 0755 "$MODPATH/META-INF/com/google/android/update-binary" 2>/dev/null

# Launcher + interpreter harus bisa dieksekusi dari shell non-root.
chcon -R u:object_r:shell_exec:s0 "$MODPATH/system/bin" 2>/dev/null || true
chcon -R u:object_r:system_file:s0 "$MODPATH/system/etc/pyvim" 2>/dev/null || true
chcon -R u:object_r:system_file:s0 "$MODPATH/system/lib64/faapyvim" 2>/dev/null || true

RUNTIME_BIN="$MODPATH/system/bin/pyvim-python3.14"
RUNTIME_HOME="$MODPATH/system/lib64/faapyvim"
PYVIM_HOME="$MODPATH/system/etc/pyvim"
RUNTIME_LDPATH="$RUNTIME_HOME/lib/python3.14/lib-dynload:$RUNTIME_HOME"

if [ ! -x "$RUNTIME_BIN" ] || [ ! -d "$RUNTIME_HOME/lib/python3.14" ] || \
   [ ! -f "$RUNTIME_HOME/libpython3.14.so" ]; then
  ui_print "! ERROR: runtime Python bundled tidak lengkap."
  ui_print "! Reinstall ZIP Faa PyVim; jangan menyalin sebagian file modul."
  exit 1
fi

ui_print "- Memeriksa runtime Python bundled..."
PYVER=$(PYTHONHOME="$RUNTIME_HOME" LD_LIBRARY_PATH="$RUNTIME_LDPATH" \
  "$RUNTIME_BIN" -c 'import sys; print(sys.version.split()[0])' 2>&1)
PYRC=$?

if [ "$PYRC" -eq 0 ]; then
  ui_print "- Runtime: Python $PYVER (arm64)"
else
  ui_print "! Peringatan: runtime belum bisa dieksekusi dari installer."
  ui_print "! $PYVER"
  ui_print "! Modul tetap dipasang; tes akan diulang setelah reboot."
fi

ui_print "- Memeriksa PyVim + dependency bundled..."
PYTHONHOME="$RUNTIME_HOME" \
LD_LIBRARY_PATH="$RUNTIME_LDPATH" \
PYTHONPATH="$PYVIM_HOME/vendor:$PYVIM_HOME" \
PYTHONDONTWRITEBYTECODE=1 \
PYTHONNOUSERSITE=1 \
  "$RUNTIME_BIN" "$PYVIM_HOME/launcher.py" --version
TESTRC=$?

if [ "$TESTRC" -eq 0 ]; then
  ui_print "- OK: PyVim siap dipakai."
else
  ui_print "! ERROR: tes PyVim gagal (kode $TESTRC)."
  ui_print "! Coba reboot lalu jalankan: pyvim --version"
  ui_print "! Jika masih gagal, reinstall modul Faa PyVim."
fi

ui_print " "
ui_print "- Selesai. Reboot, lalu jalankan: pyvim, pynvim, atau pyvi."
ui_print " "
