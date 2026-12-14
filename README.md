[English](README_EN.md) | **Bahasa Indonesia**

# Faa PyVim

Modul Magisk / KernelSU / APatch untuk **PyVim v0.4.1**, editor teks modal
yang berjalan di terminal dan ditulis dengan Python.

Python 3.14.7 (arm64) dan seluruh dependency sudah dibundel. Tidak perlu
memasang modul Python terpisah dan tidak ada `pip install` saat runtime.

Modul menyediakan tiga perintah:

```text
pyvim
pynvim
pyvi
```

Ketiganya menjalankan `pyvim.py` yang sama. `pynvim` dan `pyvi` hanya
meneruskan argumen ke `/system/bin/pyvim`.

`vi` dan `vim` sengaja **tidak** disediakan, sehingga binary bawaan ROM tetap
utuh.

## Fitur

- **Mode lengkap**: `NORMAL`, `INSERT`, `REPLACE`, `VISUAL`, dan
  `VISUAL LINE`.
- **Navigasi modal**: `h/j/k/l`, `w/b/e`, `0/^/$`, `gg`/`G`, `Enter`, tombol
  panah, dan count seperti `3w`, `2j`, atau `3G`.
- **Editing**: `i`, `a`, `I`, `A`, `o`, `O`, `x`, `X`, `s`, `S`, `D`, `C`,
  `J`, `~`, `r{karakter}`, dan `R`.
- **Operator Vim**: `d`, `y`, `c`, `>`, `<` dengan motion (`dw`, `d$`, `dd`,
  `yy`, `cc`, `dgg`, `>j`, `<<`, dan sejenisnya).
- **Indentasi**: `>>`/`<<`, `>`/`<` di Visual, `Tab`/`Shift+Tab` di
  Insert/Replace, `autoindent` saat `Enter`, serta opsi `tabstop`,
  `shiftwidth`, dan `expandtab`.
- **Visual selection**: `v` (per karakter) dan `V` (per baris), lalu `y`
  untuk copy, `d`/`x` untuk cut, `c` untuk cut + masuk Insert, `p` untuk
  menempel, `o` untuk menukar ujung selection, serta `>`/`<`/`J`/`~`.
- **Register + clipboard**: `p`/`P` menempel isi register. Saat copy, PyVim
  juga mencoba mengirim teks ke clipboard sistem lewat `pyperclip`; kalau
  tidak tersedia, register internal tetap bekerja.
- **Bracketed paste**: paste multiline tidak menyalin indentasi baris
  sebelumnya, `CRLF`/`CR` dinormalkan menjadi `LF`, dan indentasi otomatis
  tidak menumpuk saat paste.
- **Replace mode**: `R` menimpa karakter di bawah kursor; `Backspace`
  mengembalikan karakter asli, dan `Delete`/`Tab`/paste bekerja.
- **Undo/redo**: `u`, `Ctrl+Z`, `Ctrl+Y`, dengan dukungan count.
- **Multi-buffer**: `:bn`, `:bp`, `:ls`, `:buffer N`, `Ctrl+N`, `Ctrl+P`.
- **Search**: `/` maju, `?` mundur, `*`/`#` kata di bawah kursor, `n`/`N`,
  serta `ignorecase`.
- **Substitute**: `:s/old/new/` dan `:%s/old/new/g`, termasuk mode
  `ignorecase`.
- **Opsi**: `:set number`, `:set wrap`, `:set tabstop=8`,
  `:set shiftwidth=4`, `:set expandtab`, `:set autoindent`,
  `:set ignorecase`, `:set all`, dan pasangan `no...`-nya.
- **Lompat baris**: `:{nomor}`, `gg`, `G`, atau `{count}G`.
- **Simpan selalu LF**: `CRLF`/`CR` dinormalkan saat menulis file, dan file
  non-kosong selalu diakhiri satu newline.
- **CLI**: `--clean`, `--cmd`, `--no-autoindent` (alias `-n-ai`, `-na`), serta
  opsi kompatibilitas `--noplugin`, `--config PATH`, dan `-u FILE` (pemuatan
  konfigurasi belum diimplementasikan).

## Runtime Python sudah dibundel

Python sudah disertakan di dalam modul ini. Kamu **tidak perlu** memasang
[`FaaRamadhann/Magisk-Python`](https://github.com/FaaRamadhann/Magisk-Python)
lebih dulu.

```text
Python 3.14.7 (CPython, arm64-v8a / AArch64)
  interpreter : /system/bin/pyvim-python3.14
  PYTHONHOME  : /system/lib64/faapyvim
                ├─ libpython3.14.so
                ├─ libssl_python.so, libcrypto_python.so, libsqlite3_python.so
                └─ lib/python3.14/  (stdlib + lib-dynload)
```

Runtime disimpan di direktori privat `faapyvim` dengan pola yang sama seperti
FaaDL (`/system/lib64/<app>` + `PYTHONHOME` privat). Konsekuensinya:

- Tidak dibuat symlink `/system/bin/python3`, jadi modul ini tidak bentrok
  dengan modul `faapython` bila keduanya terpasang.
- File runtime hanya ada di `/system/bin/pyvim-python3.14` dan
  `/system/lib64/faapyvim`; tidak ada interpreter `python*` telanjang di
  `/system/bin`.
- Runtime yang dibundel hanya untuk arm64. Perangkat x86_64 belum didukung
  oleh rilis ini.

Launcher mengatur `PYTHONHOME`, `LD_LIBRARY_PATH`, `PYTHONPATH`,
`PYTHONDONTWRITEBYTECODE=1`, dan `PYTHONNOUSERSITE=1` sebelum menjalankan
interpreter privat.

Kalau interpreter atau stdlib yang dibundel hilang, launcher berhenti dengan
kode `127` dan mencetak:

```text
[PyVim] ERROR: interpreter bundled tidak ditemukan: /system/bin/pyvim-python3.14
[PyVim] Reinstall modul Faa PyVim.
```

## Instalasi

1. Pasang `faapyvim` dari file ZIP lewat aplikasi Magisk / KernelSU / APatch.
2. Reboot agar mount `/system/bin` dan `/system/lib64` aktif.
3. Jalankan `pyvim --version`.

Installer akan memeriksa runtime Python, source PyVim, dan dependency yang
dibundel, lalu menampilkan `OK: PyVim siap dipakai.` atau pesan error yang
jelas.

## Build

Dari root repository:

```sh
python zip.py
```

Output:

```text
build/faapyvim-v0.4.1.zip
```

ZIP berisi `module.prop` di root (bukan di dalam folder bersarang), dan
`system/bin/*` beserta interpreter disimpan dengan permission executable.

Varian lain:

```sh
python zip.py --no-version          # build/faapyvim.zip
python zip.py -o test.zip           # build/test.zip
```

`zip.py` memvalidasi sebelum menulis ZIP:

- semua file wajib dan direktori runtime tersedia;
- interpreter yang dibundel adalah ELF AArch64 (`e_machine=183`);
- versi dependency vendor cocok dengan `requirements-vendor.txt`;
- tidak ada `__pycache__` yang ikut;
- tidak ada interpreter `python*` telanjang di `/system/bin`;
- library hanya berada di bawah `system/lib64/faapyvim/`;
- shell script memakai LF, bukan CRLF;
- nama entry ZIP memakai `/`, bukan `\`;
- `module.prop` berada di root ZIP;
- launcher dan interpreter tetap memiliki executable bit.

## Dependency yang dibundel

| Paket | Versi | Lisensi | Kegunaan |
| --- | --- | --- | --- |
| `prompt_toolkit` | 3.0.53 | BSD-3-Clause | Framework TUI, visual mode, bracketed paste |
| `pygments` | 2.21.0 | BSD-2-Clause | Syntax highlighting |
| `wcwidth` | 0.2.14 | MIT | Dependency `prompt_toolkit` |
| `pyperclip` | 1.11.0 | BSD-3-Clause | Sinkronisasi clipboard sistem (opsional) |

Semua dependency pure Python. File license dan metadata disertakan di
`system/etc/pyvim/vendor/*.dist-info/`.

`wcwidth` dipin ke 0.2.14 karena wheel 0.9.x berisi ekstensi binary; 0.2.14
adalah rilis pure Python yang memenuhi kebutuhan `prompt_toolkit`
(`wcwidth>=0.1.4`).

Atribusi dan license runtime ada di
`system/etc/pyvim/runtime/NOTICE.txt` dan
`system/etc/pyvim/runtime/LICENSE-Magisk-Python.txt`.

## Penggunaan

```sh
pyvim                 # buffer kosong
pyvim main.py         # buka file
pyvim a.py b.txt      # beberapa buffer
pyvim --no-autoindent main.py     # mulai tanpa auto-indent
pyvim --cmd 'set number' main.py  # command sebelum UI
pynvim main.py        # alias
pyvi main.py          # alias
pyvim --help
pyvim --version
```

### Mode Normal

| Tombol | Fungsi |
| --- | --- |
| `h/j/k/l`, panah | Gerak kursor |
| `w/b/e` | Navigasi per kata |
| `0/^/$` | Awal baris / karakter non-spasi pertama / akhir baris |
| `gg`, `G` | Baris pertama / terakhir (`3G` ke baris 3) |
| `{count}` + motion | Ulangi gerakan, mis. `3w`, `2j`, `5l` |
| `Enter` | Turun ke baris berikutnya |
| `i/a/I/A/o/O` | Masuk Insert mode (`o`/`O` dengan auto-indent) |
| `x/X` | Hapus karakter ke depan/belakang |
| `s/S` | Hapus karakter/baris lalu Insert |
| `D/C` | Hapus sampai akhir baris / lalu Insert |
| `d/y/c` + motion | Delete/yank/change (`dw`, `d$`, `dd`, `yy`, `cc`, `dgg`) |
| `>`, `<` | Indent/outdent (`>>`, `<<`, `>j`, `<k`) |
| `J` | Gabung baris |
| `~` | Toggle besar/kecil karakter |
| `r{char}` | Ganti karakter tanpa masuk Insert |
| `R` | Masuk Replace mode (Backspace mengembalikan karakter asli) |
| `u`, `Ctrl+Z` | Undo |
| `Ctrl+Y` | Redo |
| `p/P` | Paste register setelah/sebelum kursor |
| `v/V` | Visual per karakter/baris |
| `:` | Command line |
| `/` | Search maju |
| `?` | Search mundur |
| `*`/`#` | Cari kata di bawah kursor maju/mundur |
| `n/N` | Hasil berikutnya/sebelumnya |

### Insert/Replace mode

| Tombol | Fungsi |
| --- | --- |
| `Tab` | Sisipkan tab/spasi sesuai `tabstop` dan `expandtab` |
| `Shift+Tab` | Outdent baris saat ini |
| `Enter` | Baris baru dengan auto-indent |
| `Ctrl+S` | Simpan |
| `Ctrl+N`/`Ctrl+P` | Buffer berikutnya/sebelumnya |
| Paste | Indentasi hasil paste tidak menumpuk |

### Visual mode

| Tombol | Fungsi |
| --- | --- |
| `y`, `Ctrl+C` | Copy selection ke register + clipboard sistem |
| `d/x` | Cut selection |
| `c` | Cut selection lalu masuk Insert |
| `p/P` | Ganti selection dengan isi register |
| `v` | Ganti Visual karakter ↔ Visual baris |
| `o` | Tukar ujung selection |
| `>`, `<` | Indent/outdent baris yang dipilih |
| `J` | Gabung baris yang dipilih |
| `~` | Toggle besar/kecil karakter yang dipilih |
| `h/j/k/l`, `w/b/e`, `0/$`, `G` | Perluas selection (dengan count) |

### Ex commands

| Command | Fungsi |
| --- | --- |
| `:w`, `:w file` | Simpan |
| `:q`, `:q!` | Keluar / keluar paksa |
| `:wq` | Simpan lalu keluar |
| `:x` | Simpan bila ada perubahan, lalu keluar |
| `:e file` | Buka file |
| `:bn`, `:bp` | Buffer berikutnya/sebelumnya |
| `:ls`, `:buffer N` | Daftar/pilih buffer |
| `:set number`, `:set nonumber` | Tampilkan/sembunyikan nomor baris |
| `:set wrap`, `:set nowrap` | Aktifkan/nonaktifkan wrap |
| `:set tabstop=8` | Lebar tab |
| `:set shiftwidth=4` | Lebar indentasi |
| `:set expandtab`, `:set noexpandtab` | Tab menjadi spasi / tab asli |
| `:set autoindent`, `:set noautoindent` | Auto-indent saat Enter |
| `:set ignorecase`, `:set noignorecase` | Pencarian tidak peka huruf besar/kecil |
| `:set all` | Tampilkan semua opsi |
| `:s/old/new/`, `:%s/old/new/g` | Substitute |
| `:{nomor}` | Lompat ke baris |
| `:help` | Bantuan singkat |

## Line ending

Saat menyimpan, PyVim menormalkan `CRLF` dan `CR` menjadi `LF`, lalu menulis
byte UTF-8 mentah tanpa konversi newline dari OS. File non-kosong selalu
diakhiri satu newline, sedangkan file yang isinya hanya satu baris kosong
(`"\n"`) tetap dipertahankan.

## Perubahan 0.4.1

- **CLI auto-indent**: `pyvim --no-autoindent`, `-n-ai`, dan `-na` memulai
  editor dengan auto-indent mati (setara `:set noautoindent`). Auto-indent
  tetap aktif secara default dan masih bisa diubah lewat `:set ai` / `:set noai`.
- Opsi baru muncul di `pyvim --help` dan epilog bantuan `-h`.
- Tidak ada perubahan perilaku lain; 0.4.0 tetap menjadi basis fitur.

## Perubahan 0.4.0

Rilis ini membawa editing ala Vim yang jauh lebih lengkap:

- **Operator + motion**: `d`, `y`, `c`, `>`, `<` mendukung `dw`, `d$`, `dd`,
  `yy`, `cc`, `dgg`, `yG`, `>j`, `<<`, dan kombinasi linewise lainnya.
- **Count**: `3w`, `2j`, `d2w`, `2dd`, `3G`, `5x`, `3~`, `2p`, dan count pada
  mode Visual.
- **Navigasi**: `gg`/`G`, `Enter`, serta perbaikan gerak `w`/`b`/`e` dan `$`.
- **Editing baru**: `X`, `s`, `S`, `Y`, `J`, `~`, `r{karakter}`, dan
  `r<Enter>`.
- **Indentasi**: `>>`/`<<`, indent di Visual, `Tab`/`Shift+Tab`, dan
  `autoindent` saat `Enter`.
- **Opsi `:set`**: `tabstop`, `shiftwidth`, `expandtab`, `autoindent`,
  `ignorecase`, `number`, `wrap`, `:set all`, serta bentuk `no...`.
- **Pencarian**: `*`/`#` untuk kata di bawah kursor dan dukungan
  `ignorecase` pada pencarian serta `:s`.
- **Visual mode**: `o` menukar ujung selection, `p` mengganti selection
  dengan register, serta `>`, `<`, `J`, dan `~`.
- **Penyimpanan**: file non-kosong selalu ditulis dengan satu newline akhir;
  buffer kosong dari file `"\n"` tidak berubah menjadi kosong.
- **Paste + auto-indent**: indentasi hasil paste tidak lagi menumpuk
  (perbaikan khusus 0.4.0).
- Perbaikan bug: delete baris terakhir, paste linewise, replace karakter,
  undo untuk `c`/`s`, dan cursor setelah menghapus karakter terakhir.

## Lisensi

Kode Faa PyVim dilisensikan di bawah **GNU General Public License v3.0 atau
lebih baru (GPL-3.0-or-later)**. Teks lengkapnya ada di [`LICENSE`](LICENSE).

Komponen pihak ketiga tetap memakai lisensinya masing-masing:

| Komponen | Lisensi |
| --- | --- |
| CPython 3.14.7 | PSF License |
| prompt_toolkit | BSD-3-Clause |
| Pygments | BSD-2-Clause |
| wcwidth | MIT |
| pyperclip | BSD-3-Clause |
| Faa Magisk Python (packaging/wrapper) | MIT |

Notice lengkap ada di `system/etc/pyvim/runtime/NOTICE.txt`,
`system/etc/pyvim/runtime/LICENSE-Magisk-Python.txt`, dan
`system/etc/pyvim/vendor/*.dist-info/`.

## Catatan

- Sudah divalidasi secara statis dan dengan Python host 3.15.2; eksekusi di
  perangkat belum bisa dilakukan karena tidak ada perangkat Android yang
  terhubung lewat adb.
- Runtime menambah sekitar 30,5 MB (uncompressed) ke modul; ZIP sekitar 11,2 MB.
- Clipboard sistem bergantung pada tool clipboard yang tersedia di Android.
  Kalau `pyperclip` gagal, copy tetap masuk ke register internal dan paste
  `p`/`P` tetap bekerja.
- `/system` bersifat read-only, jadi launcher mengatur
  `PYTHONDONTWRITEBYTECODE=1`.
- `PYTHONNOUSERSITE=1` mencegah site-packages pengguna menimpa dependency
  yang dibundel.
- Modul ini tidak mengubah Faa Magisk Python, FaaDL, atau binary `vi`/`vim`
  bawaan ROM.

## Troubleshooting

| Gejala | Solusi |
| --- | --- |
| `[PyVim] ERROR: interpreter bundled tidak ditemukan` | Reinstall ZIP PyVim; jangan menyalin file modul secara manual. |
| `[PyVim] ERROR: runtime Python bundled tidak lengkap` | Reinstall ZIP; struktur runtime tidak utuh. |
| `[PyVim] ERROR: dependency bundled ... tidak ditemukan` | Reinstall ZIP; folder vendor tidak lengkap. |
| `pyvim: not found` | Reboot setelah memasang modul; cek `ls -l /system/bin/pyvim`. |
| Copy berhasil tapi clipboard sistem kosong | Normal di sebagian perangkat; gunakan `p`/`P` dari register internal. |
| Editor terbuka tapi tombol tidak berfungsi | Pakai terminal/TTY sungguhan (`adb shell`, terminal emulator, atau root shell). |
| Perangkat x86_64 | Belum didukung; runtime yang dibundel hanya arm64. |
