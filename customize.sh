#!/system/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Faa Ramadhan
# customize.sh - Faa PyVim (Magisk / KernelSU / APatch)
#
# Dua varian:
#   Built-in : CPython 3.14.7 (arm64) dibundel secara privat di dalam modul.
#   Single   : tanpa Python; memakai python3 dari modul Python luar.
#
# Varian Single butuh SALAH SATU dari:
#   - Faa Magisk Python (id: faapython)
#   - Faa Python3       (id: faapythn)
# Keduanya memasang /system/bin/python3, jadi jangan dipasang bersamaan.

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

RUNTIME_BIN="$MODPATH/system/bin/pyvim-python3.14"
RUNTIME_HOME="$MODPATH/system/lib64/faapyvim"
PYVIM_HOME="$MODPATH/system/etc/pyvim"

if [ -f "$RUNTIME_BIN" ]; then
  VARIANT="Built-in"
  VARIANT_NOTE="Python 3.14.7 (arm64) bundled"
else
  VARIANT="Single"
  VARIANT_NOTE="tanpa Python bundled (pakai modul Python luar)"
fi

python_label() {
  case "$1" in
    faapython) echo "Faa Magisk Python" ;;
    faapythn) echo "Faa Python3" ;;
    *) echo "$1" ;;
  esac
}

find_python_modules() {
  FOUND=""
  for base in /data/adb/modules /data/adb/modules_update; do
    [ -d "$base" ] || continue
    for dir in "$base"/*; do
      [ -d "$dir" ] || continue
      id=$(basename "$dir")
      [ "$id" = "faapyvim" ] && continue
      [ -e "$dir/disable" ] && continue
      [ -e "$dir/remove" ] && continue
      [ -f "$dir/system/bin/python3" ] || continue
      case " $FOUND " in
        *" $id "*) continue ;;
      esac
      FOUND="${FOUND}${FOUND:+ }$id"
    done
  done
}

ui_print " "
ui_print "   =========================================="
ui_print "      Faa PyVim v$MODVER"
ui_print "      varian: $VARIANT"
ui_print "      editor teks berbasis mode terminal"
ui_print "      $VARIANT_NOTE"
ui_print "      by Faa Ramadhan"
ui_print "   =========================================="
ui_print " "

ui_print "- Mengatur izin (permission)..."
if command -v set_perm_recursive >/dev/null 2>&1; then
  set_perm_recursive "$MODPATH" 0 0 0755 0644
  set_perm_recursive "$MODPATH/system/bin" 0 0 0755 0755
  set_perm_recursive "$MODPATH/system/etc/pyvim" 0 0 0755 0644
  if [ -d "$MODPATH/system/lib64" ]; then
    set_perm_recursive "$MODPATH/system/lib64" 0 0 0755 0644
  fi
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
if [ -d "$RUNTIME_HOME" ]; then
  chcon -R u:object_r:system_file:s0 "$RUNTIME_HOME" 2>/dev/null || true
fi

if [ "$VARIANT" = "Built-in" ]; then
  RUNTIME_LDPATH="$RUNTIME_HOME/lib/python3.14/lib-dynload:$RUNTIME_HOME"

  if [ ! -x "$RUNTIME_BIN" ] || [ ! -d "$RUNTIME_HOME/lib/python3.14" ] || \
     [ ! -f "$RUNTIME_HOME/libpython3.14.so" ]; then
    ui_print "! ERROR: runtime Python bundled tidak lengkap."
    ui_print "! Reinstall ZIP Faa PyVim varian Built-in."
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
else
  ui_print "- Varian Single: mencari modul Python yang aktif..."
  find_python_modules
  PYCOUNT=0
  for id in $FOUND; do
    PYCOUNT=$((PYCOUNT + 1))
  done

  if [ "$PYCOUNT" -eq 0 ]; then
    ui_print "! PERINGATAN: belum ada modul Python yang terdeteksi."
    ui_print "! Varian Single butuh salah satu:"
    ui_print "!   - Faa Magisk Python (faapython)"
    ui_print "!   - Faa Python3 (faapythn)"
    ui_print "! Pasang satu saja, reboot, lalu jalankan pyvim."
  elif [ "$PYCOUNT" -eq 1 ]; then
    ui_print "- Modul Python terdeteksi: $(python_label "$FOUND")"
  else
    ui_print "! PERINGATAN: ada $PYCOUNT modul Python terpasang:"
    for id in $FOUND; do
      ui_print "!   - $(python_label "$id") ($id)"
    done
    ui_print "! Pakai SALAH SATU saja. Keduanya memasang /system/bin/python3,"
    ui_print "! jadi bisa saling bentrok kalau dipasang bersamaan."
    ui_print "! Nonaktifkan atau hapus salah satunya, lalu reboot."
  fi

  PYBIN=""
  for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
      PYBIN=$(command -v "$candidate")
      break
    fi
  done

  if [ -n "$PYBIN" ]; then
    PYVER=$("$PYBIN" -c 'import sys; print(".".join(map(str, sys.version_info[:3])))' 2>&1)
    if [ $? -eq 0 ]; then
      ui_print "- python3: $PYBIN (Python $PYVER)"
    else
      ui_print "! Peringatan: $PYBIN tidak bisa dijalankan: $PYVER"
    fi

    ui_print "- Memeriksa PyVim + dependency bundled..."
    PYTHONPATH="$PYVIM_HOME/vendor:$PYVIM_HOME" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONNOUSERSITE=1 \
      "$PYBIN" "$PYVIM_HOME/launcher.py" --version
    TESTRC=$?

    if [ "$TESTRC" -eq 0 ]; then
      ui_print "- OK: PyVim siap dipakai."
    else
      ui_print "! ERROR: tes PyVim gagal (kode $TESTRC)."
      ui_print "! Pastikan modul Python memakai Python 3.10+ dan tidak bentrok."
      ui_print "! Coba reboot lalu jalankan: pyvim --version"
    fi
  else
    ui_print "! python3 belum aktif saat instalasi."
    ui_print "! Pasang modul Python (salah satu), reboot, lalu jalankan: pyvim --version"
  fi
fi

ui_print " "
ui_print "- Selesai. Reboot, lalu jalankan: pyvim, pynvim, atau pyvi."
if [ "$VARIANT" = "Single" ]; then
  ui_print "- Ingat: pakai salah satu modul Python saja (faapython ATAU faapythn)."
fi
ui_print " "
