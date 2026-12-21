[English](README_EN.md) | **Bahasa Indonesia**

# Faa PyVim

Modul Magisk / KernelSU / APatch untuk **PyVim v0.5.3**, editor teks berbasis
mode yang berjalan di terminal dan ditulis dengan Python.

Python 3.14.7 (arm64) dan seluruh dependency dibundel pada varian **Built-in**.
Varian **Single** tidak membawa Python dan memakai modul Python luar. Tidak ada
`pip install` saat runtime di kedua varian.

Rilis 0.5.3 menambahkan **Search Studio**: panel bawah untuk cari & ganti
literal multiline yang dibuka dengan `:sr`/`:search-ui` (`:sr s` untuk mode
search-only, `:sr sr` untuk search & replace). Field Find dan Replace adalah
input multiline independen (`Ctrl+Enter` menambah baris baru), semua match
di-highlight termasuk lintas baris, `F3`/`Shift+F3` berpindah match dengan
wraparound, `Ctrl+R` mengganti match saat ini dan `Ctrl+Shift+R` mengganti semua
dengan konfirmasi — masing-masing satu langkah undo. Rilis ini juga memperbaiki
parsing `--cmd` untuk nilai berawalan `-` seperti `-1s/foo/bar/` (bentuk
`--cmd VALUE` maupun `--cmd=VALUE`, urutan `--cmd` berulang dipertahankan) dan
merapikan layout panel. Fitur 0.5.2 tetap dipertahankan: konfigurasi startup
dan `--cmd` berjalan terhadap state editor sebelum UI dibangun, error
konfigurasi memuat path/baris/command/alasan, `:set` multi-token divalidasi
sebelum diterapkan, `file_fingerprint()` memakai satu deskriptor dengan cek
metadata sebelum/sesudah hashing, fingerprint mencakup permission/owner/group,
dan paste di Insert/Replace tetap satu langkah undo. Fitur 0.5.1 dan 0.5.0 juga
tetap ada: rekonsiliasi EOL cepat untuk file berulang, simpan atomik tanpa
mengubah umask proses, pembacaan satu deskriptor dengan batas ukuran,
`--cmd` headless tanpa peringatan non-TTY, integritas file (encoding ketat, BOM
UTF-8, EOL per baris, simpan atomik, proteksi perubahan eksternal, symlink),
undo/redo yang menjaga posisi kursor, multi-buffer, proteksi file besar/binary,
dan `--config`/`-u`.

## Varian

Mulai v0.4.1 modul tersedia dalam dua paket. Pilih **satu** saja; keduanya
memakai id `faapyvim`, jadi memasang paket lain akan menggantikan versi
sebelumnya.

| Varian | ZIP | Isi |
| --- | --- | --- |
| **Built-in** | `faapyvim_0.5.3_Built-in.zip` | Python 3.14.7 (arm64) + dependency dibundel. Tidak perlu modul Python. |
| **Single** | `faapyvim_0.5.3_single.zip` | Tanpa Python. Butuh modul Python luar. |

Varian **Single** memakai `python3` dari salah satu modul berikut:

- [Faa Magisk Python](https://github.com/FaaRamadhann/Magisk-Python) (`faapython`)
- [Faa Python3](https://github.com/FaaRamadhann/Faa-Python) (`faapythn`)

> **Peringatan:** pasang **salah satu** modul Python saja. Keduanya memasang
> `/system/bin/python3`, jadi kalau dipasang bersamaan bisa saling bentrok.
> Installer varian Single akan memberi peringatan bila mendeteksi dua modul
> Python sekaligus atau tidak menemukan modul Python.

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
- **Navigasi berbasis mode**: `h/j/k/l`, `w/b/e`, `0/^/$`, `gg`/`G`, `Enter`, tombol
  panah, dan count seperti `3w`, `2j`, atau `3G`.
- **Editing**: `i`, `a`, `I`, `A`, `o`, `O`, `x`, `X`, `s`, `S`, `D`, `C`,
  `J`, `~`, `r{karakter}`, dan `R`.
- **Operator Vim**: `d`, `y`, `c`, `>`, `<` dengan motion (`dw`, `d$`, `dd`,
  `yy`, `cc`, `dgg`, `>j`, `<<`, dan sejenisnya).
- **Indentasi**: `>>`/`<<`, `>`/`<` di Visual, `Tab`/`Shift+Tab` di
  Insert/Replace, `autoindent` saat `Enter` (default aktif; bisa dimatikan
  dengan `--no-autoindent`/`-n-ai`/`-na` atau `:set noautoindent`), serta opsi
  `tabstop`, `shiftwidth`, dan `expandtab`.
- **Visual selection**: `v` (per karakter) dan `V` (per baris), lalu `y`
  untuk copy, `d`/`x` untuk cut, `c` untuk cut + masuk Insert, `p` untuk
  menempel, `o` untuk menukar ujung selection, serta `>`/`<`/`J`/`~`.
- **Register + clipboard**: `p`/`P` menempel isi register. Saat copy, PyVim
  juga mencoba mengirim teks ke clipboard sistem lewat `pyperclip`; kalau
  tidak tersedia, register internal tetap bekerja.
- **Bracketed paste**: paste multiline tidak menyalin indentasi baris
  sebelumnya, `CRLF`/`CR` dinormalkan menjadi `LF`, dan indentasi otomatis
  tidak menumpuk saat paste. Paste dalam jumlah besar menjadi satu langkah
  undo.
- **Replace mode**: `R` menimpa karakter di bawah kursor; `Backspace`
  mengembalikan karakter asli, dan `Delete`/`Tab`/paste bekerja.
- **Undo/redo**: `u`, `Ctrl+Z`, `Ctrl+Y`, dengan dukungan count. Riwayat
  independen per buffer, menyimpan posisi kursor sebelum/sesudah perubahan,
  dan dibatasi `--undo-levels` / `--undo-max-chars`.
- **Multi-buffer**: `:e FILE`, `:bn`, `:bp`, `:ls`/`:buffers`, `:buffer N`,
  `:bd`/`:bd!`, `Ctrl+N`, `Ctrl+P`.
- **Search**: `/` maju, `?` mundur, `*`/`#` kata di bawah kursor, `n`/`N`,
  serta `ignorecase`.
- **Search Studio**: `:sr`/`:search-ui` membuka panel bawah untuk cari & ganti
  literal multiline (`:sr s` search-only, `:sr sr` search & replace). Field
  Find dan Replace adalah buffer input multiline independen yang tidak menyentuh
  buffer editor atau status modified-nya; semua match di-highlight termasuk
  lintas baris, match aktif dibedakan, dan `F3`/`Shift+F3` berpindah match
  dengan wraparound. `Ctrl+R` mengganti match saat ini, `Ctrl+Shift+R` mengganti
  semua setelah konfirmasi eksplisit; keduanya satu langkah undo. `ignorecase`
  berlaku dan pipeline simpan file tetap menjaga BOM, encoding, EOL, dan final
  newline.
- **Substitute**: `:s/old/new/` dan `:%s/old/new/g`, termasuk mode
  `ignorecase`.
- **Opsi**: `:set number`, `:set wrap`, `:set tabstop=8`,
  `:set shiftwidth=4`, `:set expandtab`, `:set autoindent`,
  `:set ignorecase`, `:set all`, dan pasangan `no...`-nya, plus
  `maxfilesize`, `undolevels`, `undomaxchars`.
- **Lompat baris**: `:{nomor}`, `gg`, `G`, atau `{count}G`.
- **Integritas file**: decoding ketat, BOM UTF-8 dipertahankan, EOL campuran
  (LF/CRLF/CR) dan status final newline dipertahankan, simpan atomik, proteksi
  perubahan eksternal, dukungan symlink, file kosong/`\n`/baris kosong akhir
  round-trip byte-per-byte.
- **Proteksi file besar/binary**: batas `--max-file-size` (default 10 MiB),
  pembacaan satu deskriptor dengan batas ukuran yang ditegakkan saat membaca
  dan cek identitas sebelum/sesudah baca, peringatan file besar, dan penolakan
  file binary.
- **CLI**: `--clean`, `--cmd`, `--no-autoindent` (`-n-ai`, `-na`),
  `--encoding`, `--max-file-size`, `--undo-levels`, `--undo-max-chars`,
  `--config PATH`/`-u FILE`, `--noplugin` (no-op), `--help`, `--version`.
  `--cmd` menerima nilai yang berawalan `-` (mis. `--cmd '-1s/foo/bar/'`
  atau `--cmd='-1s/foo/bar/'`); urutan `--cmd` berulang dipertahankan.
  Jika `--cmd`/config meminta keluar sebelum UI, PyVim berjalan headless tanpa
  inisialisasi terminal dan tanpa peringatan non-TTY.

## Runtime Python (varian Built-in)

Di varian **Built-in**, Python disertakan di dalam modul. Kamu **tidak perlu**
memasang
[`FaaRamadhann/Magisk-Python`](https://github.com/FaaRamadhann/Magisk-Python)
lebih dulu. Varian **Single** tidak memuat runtime ini; lihat bagian Varian.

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
- Runtime yang dibundel (varian Built-in) hanya untuk arm64. Perangkat x86_64
  belum didukung oleh rilis ini; varian Single mengikuti arsitektur modul
  Python luar yang dipakai.

Launcher mengatur `PYTHONHOME`, `LD_LIBRARY_PATH`, `PYTHONPATH`,
`PYTHONDONTWRITEBYTECODE=1`, dan `PYTHONNOUSERSITE=1` sebelum menjalankan
interpreter privat. Pada varian Single, launcher memakai `python3` dari modul
Python luar dan hanya menambahkan `PYTHONPATH` ke folder `vendor` PyVim.

Kalau interpreter atau stdlib yang dibundel hilang, launcher berhenti dengan
kode `127` dan mencetak:

```text
[PyVim] ERROR: runtime Python bundled tidak lengkap di /system/lib64/faapyvim.
[PyVim] Reinstall modul Faa PyVim varian Built-in, atau pakai varian Single.
```

## Instalasi

1. Pilih ZIP: `faapyvim_0.5.3_Built-in.zip` atau
   `faapyvim_0.5.3_single.zip`.
2. Pasang lewat aplikasi Magisk / KernelSU / APatch.
3. Reboot agar mount `/system/bin` dan `/system/lib64` aktif.
4. Khusus varian Single, pastikan salah satu modul Python (`faapython` atau
   `faapythn`) sudah terpasang dan **hanya satu** yang aktif.
5. Jalankan `pyvim --version` untuk memastikan versi `0.5.3`.

Installer memeriksa varian secara otomatis: Built-in menguji runtime dan
dependency yang dibundel, sedangkan Single mencari modul Python, memberi
peringatan bila ada dua atau nol modul, lalu menguji `python3` dan PyVim.
Hasil yang diharapkan: `OK: PyVim siap dipakai.`.

## Build

Dari root repository:

```sh
python zip.py
```

Output (dua varian sekaligus):

```text
build/faapyvim_0.5.3_Built-in.zip
build/faapyvim_0.5.3_single.zip
```

ZIP berisi `module.prop` di root (bukan di dalam folder bersarang), dan file
yang dapat dieksekusi (launcher, plus interpreter untuk Built-in) disimpan
dengan permission executable.

Varian lain:

```sh
python zip.py --variant builtin     # hanya Built-in
python zip.py --variant single      # hanya single
python zip.py --no-version          # faapyvim_Built-in.zip, faapyvim_single.zip
python zip.py --variant single -o test.zip
```

`zip.py` memvalidasi sebelum menulis ZIP:

- semua file wajib tersedia (runtime hanya untuk Built-in);
- interpreter yang dibundel adalah ELF AArch64 (`e_machine=183`);
- versi dependency vendor cocok dengan `requirements-vendor.txt`;
- versi `module.prop` cocok dengan `VERSION` di `system/etc/pyvim/pyvim.py`;
- tidak ada `__pycache__` yang ikut;
- tidak ada interpreter `python*` telanjang di `/system/bin`;
- library hanya berada di bawah `system/lib64/faapyvim/`;
- ZIP varian single tidak memuat runtime Python sama sekali;
- shell script memakai LF, bukan CRLF;
- nama entry ZIP memakai `/`, bukan `\`;
- `module.prop` berada di root ZIP;
- launcher (dan interpreter untuk Built-in) tetap memiliki executable bit.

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
pyvim input.txt --cmd '%s/old/new/g' --cmd w --cmd q   # headless
pyvim --cmd '-1s/foo/bar/' file.txt   # nilai --cmd berawalan '-'
pyvim --config startup.exrc main.py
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
| `:w`, `:w file`, `:w! [file]` | Simpan (opsional paksa / ke file lain) |
| `:q`, `:q!` | Keluar / keluar paksa |
| `:qall`, `:qa`, `:qall!`, `:quitall` | Keluar dari semua buffer (cek perubahan) |
| `:wq` | Simpan lalu keluar |
| `:x` | Simpan bila ada perubahan, lalu keluar |
| `:wall`, `:wa`, `:wall!` | Simpan semua buffer yang berubah |
| `:e file` | Buka file / pindah ke buffer yang sudah ada |
| `:bn`, `:bp` | Buffer berikutnya/sebelumnya |
| `:ls`, `:buffers`, `:buffer N` | Daftar/pilih buffer |
| `:bd`, `:bd! [N]` | Hapus buffer (ditolak bila berubah tanpa `!`) |
| `:set number`, `:set nonumber` | Tampilkan/sembunyikan nomor baris |
| `:set wrap`, `:set nowrap` | Aktifkan/nonaktifkan wrap |
| `:set tabstop=8` | Lebar tab |
| `:set shiftwidth=4` | Lebar indentasi |
| `:set expandtab`, `:set noexpandtab` | Tab menjadi spasi / tab asli |
| `:set autoindent`, `:set noautoindent` | Auto-indent saat Enter |
| `:set ignorecase`, `:set noignorecase` | Pencarian tidak peka huruf besar/kecil |
| `:set maxfilesize=SIZE` | Batas ukuran file (0 = tanpa batas) |
| `:set undolevels=N`, `:set undomaxchars=N` | Batas undo per buffer |
| `:set all` | Tampilkan semua opsi |
| `:s/old/new/`, `:%s/old/new/g` | Substitute (literal, bukan regex) |
| `:sr [s\|sr]`, `:search-ui [s\|sr]` | Buka Search Studio (search-only / search & replace) |
| `:{nomor}` | Lompat ke baris |
| `:help` | Bantuan singkat |

### Search Studio

`:sr` atau `:search-ui` membuka panel bawah dalam mode search & replace;
`:sr s` membuka mode search-only dan `:sr sr` mode search & replace. Field
`Find:` dan `Replace:` adalah input multiline independen (`Ctrl+Enter`
menyisipkan baris baru) dan tidak mengubah buffer editor sampai replace
dijalankan. Pencarian bersifat literal (tanpa regex), non-overlapping, dan bisa
lintas baris; `:set ignorecase` berlaku.

| Tombol | Fungsi |
| --- | --- |
| `Enter` | Jalankan pencarian / segarkan preview |
| `Tab`/`Shift+Tab` | Pindah field Find ↔ Replace |
| `Ctrl+Enter` | Sisipkan baris baru di field Find/Replace |
| `F3`/`Shift+F3` | Match berikutnya/sebelumnya (wraparound) |
| `Ctrl+R` | Replace Current (satu langkah undo) |
| `Ctrl+Shift+R` | Replace All dengan konfirmasi `[Y]`/`[N]`/`Esc` (satu langkah undo) |
| `Esc` | Tutup panel (atau batalkan konfirmasi yang tertunda) |

## Opsi command line

| Opsi | Fungsi |
| --- | --- |
| `FILE ...` | Buka satu atau lebih file sebagai buffer (duplikat tidak dibuka dua kali) |
| `-v`, `--version` | Cetak `pyvim 0.5.3` lalu keluar |
| `--clean` | Mulai dengan pengaturan default; abaikan `--config`/`-u` |
| `--no-autoindent`, `-n-ai`, `-na` | Mulai dengan auto-indent mati |
| `--encoding ENCODING` | Encoding buka/simpan (default `utf-8`, BOM UTF-8 dipertahankan) |
| `--max-file-size SIZE` | Tolak file lebih besar dari SIZE byte (default 10 MiB; `K`/`M`/`G`; `0` = tanpa batas) |
| `--undo-levels N` | Maksimum langkah undo per buffer (default 500; `0` = mati) |
| `--undo-max-chars N` | Anggaran memori undo per buffer dalam karakter (default 50.000.000) |
| `--config PATH`, `-u FILE` | Muat file perintah Ex saat startup (UTF-8, satu command per baris, `"` komentar, `:` opsional); gagal dengan nomor baris dan exit 1 |
| `--cmd COMMAND` | Jalankan command Ex sebelum UI (bisa diulang; nilai berawalan `-` seperti `-1s/foo/bar/` diterima, baik `--cmd VALUE` maupun `--cmd=VALUE`) |
| `--noplugin` | Diterima untuk kompatibilitas; tidak ada sistem plugin |

Argumen tidak valid, encoding tidak dikenal, atau ukuran salah keluar dengan
kode 2. Error startup file/config mencetak `PyVim: ...` ke stderr dan keluar
dengan kode 1 sebelum UI.

## Integritas file

### Encoding

- File didekode secara **ketat**. Byte tidak valid tidak diganti `U+FFFD` dan
  data binary tidak pernah diam-diam dibuka sebagai teks.
- Encoding default UTF-8. BOM UTF-8 dideteksi otomatis dan dipertahankan saat
  simpan (`utf-8-sig`). Encoding lain (termasuk UTF-16 tanpa BOM atau code page
  lama) harus dipilih eksplisit dengan `--encoding ENCODING`; PyVim tidak
  menebak.
- Jika decoding gagal, file tidak ditambahkan sebagai buffer yang bisa ditulis.
  PyVim menampilkan error berisi offset byte dan encoding serta cara membuka
  ulang, mis. `pyvim --encoding latin-1 'file.txt'`. Buffer yang sudah ada tidak
  tersentuh bila `:e FILE` gagal.
- Saat menyimpan, buffer memakai encoding-nya sendiri (file BOM UTF-8 tetap
  BOM; latin-1 tetap latin-1). Encoding tidak pernah diubah diam-diam. Jika
  teks tidak bisa di-encode, simpan gagal dan file di disk dibiarkan utuh.

### Line ending dan final newline

- LF, CRLF, CR, dan line ending campuran dipertahankan. Secara internal buffer
  memakai `\n`; terminator di disk disimpan sebagai metadata per baris.
- **Baris yang tidak berubah mempertahankan terminator aslinya**, termasuk pada
  file EOL campuran dan saat baris dipindah atau diduplikasi. Baris yang
  sebelumnya tidak punya terminator (karena baris terakhir) mendapat terminator
  baris sebelumnya (atau EOL dominan file) bila tidak lagi menjadi baris
  terakhir.
- **Baris baru atau berubah** mendapat terminator baris sebelumnya di buffer
  saat ini; baris pertama memakai EOL dominan file (EOL pertama yang muncul
  menang saat seri; default `\n`).
- **Keberadaan final newline** dipertahankan. Baris terakhir yang berubah tetap
  mempertahankan status final newline file. Jika baris ditambahkan setelah baris
  terakhir asli, baris terakhir baru memakai terminator baris sebelumnya (atau
  EOL dominan).
- File yang sudah ada round-trip byte-per-byte bila tidak diubah. Buffer baru
  tanpa nama menulis teks non-kosong dengan `\n` akhir; buffer kosong menulis
  file kosong.
- File kosong, file hanya-newline (`\n`), dan baris kosong di akhir (`a\n\n`)
  round-trip persis.
- **Algoritma rekonsiliasi (0.5.1)**: pencocokan bergaya patience-diff: prefix/
  suffix yang sama, lalu anchor baris unik lewat longest increasing subsequence,
  rekursif memecah celah, dengan fallback greedy linear berkedalaman terbatas
  untuk area tanpa anchor unik (mis. ribuan baris identik/kosong). Menggantikan
  `difflib.SequenceMatcher` yang kuadratik pada input berulang. Baris tidak
  berubah mempertahankan terminator persis; baris duplikat/dipindah mengikuti
  kebijakan deterministik (anchor unik berurutan dulu, lalu kemunculan greedy
  berurutan, lalu kemunculan baseline pertama yang belum terpakai untuk teks
  yang sama).

### Simpan atomik

`:w [FILE]` / `:w! [FILE]` menulis secara atomik:

1. File sementara (`.NAME.<random>.tmp`) dibuat di direktori target dengan
   `os.open(..., O_WRONLY | O_CREAT | O_EXCL, 0o666)` (plus flag platform
   seperti `O_BINARY`/`O_CLOEXEC`/`O_NOFOLLOW` bila tersedia). `O_EXCL` tidak
   pernah menimpa file yang sudah ada; mode `0o666` membuat OS menerapkan umask
   aktif secara alami. Umask proses global tidak pernah dibaca atau diubah.
2. Semua byte hasil encoding ditulis, di-flush, dan di-`fsync()`.
3. Permission file lama disalin ke file sementara sebelum replace; di POSIX
   ownership file lama dipertahankan best-effort sebelum permission diterapkan.
   File baru memakai mode yang diberikan kernel dari `0o666` di bawah umask
   aktif (Windows tidak punya bit permission POSIX/umask).
4. Sebelum replace, cek perubahan eksternal dijalankan ulang (lihat di bawah).
5. `os.replace()` menukar file sementara ke posisi target; di POSIX direktori
   induk juga di-`fsync()` best-effort. Di Windows replace memakai semantik
   atomic file replace platform. Fingerprint buffer diambil dari file sementara
   yang benar-benar dipasang, bukan dihitung ulang dari path setelah replace.

Jika terjadi kegagalan (permission, disk penuh, direktori hilang/bukan
direktori, `fsync` gagal, `os.replace` gagal, perubahan eksternal), file
sementara dihapus, target asli tidak berubah, dan buffer tetap ditandai
berubah. Menyimpan ke path bersarang membuat direktori induk yang belum ada
(perbedaan yang didokumentasikan dari Vim).

**Symlink:** menyimpan lewat symlink me-resolve symlink dan mengganti file
target asli di direktorinya sendiri, sehingga symlink tetap ada dan tetap
menunjuk ke target yang sudah diperbarui.

### Deteksi perubahan eksternal

Setiap file yang dimuat/disimpan diberi fingerprint: ukuran, `mtime_ns`,
inode/device (bila tersedia), bit permission, owner/group (bila tersedia), dan
hash konten SHA-256. `file_fingerprint()` membuka file satu kali, membaca byte
lewat deskriptor yang sama, membandingkan `fstat()` sebelum dan sesudah hashing,
lalu memastikan path masih menunjuk file yang sama; inkonsistensi menghasilkan
`None`, bukan snapshot campuran. Sebelum `:w` menulis file sementara dan lagi
tepat sebelum `os.replace`, PyVim memeriksa target:

- Konten/ukuran/mtime/metadata (termasuk permission/owner) berubah → simpan
  dibatalkan dengan peringatan yang menyebut nama file; file di disk tidak
  disentuh dan buffer tetap berubah.
- File dihapus, di-rename, atau diganti → simpan dibatalkan.
- Buffer untuk path yang belum ada menemukan file dibuat di disk → simpan
  dibatalkan.

`:w!` memaksa tulis dan melewati cek. `:wq`, `:x`, `:wall`, `:qall` tidak
pernah memaksa: `:wq` tidak keluar bila tulis dibatalkan, dan `:wall!`/`:bd!`/
`:qall!` harus memakai `!` eksplisit. `:wall` melaporkan kegagalan per buffer
dan melanjutkan.

## Undo dan redo

- Riwayat independen per buffer dan menyimpan teks buffer plus posisi kursor
  sebelum dan sesudah tiap perubahan. `u`/`Ctrl+Z` mengembalikan posisi kursor
  sebelum perubahan; `Ctrl+Y` (redo) mengembalikan posisi kursor setelah
  perubahan.
- Satu sesi Insert atau Replace adalah satu langkah undo (Enter, Tab,
  auto-indent, dan paste bracketed/mentah dalam sesi itu digabung). Visual-
  change dan operator baris masing-masing satu langkah. Paste besar satu
  langkah undo.
- Perubahan baru setelah undo menghapus cabang redo. Undo/redo keluar dari
  Visual mode dan membersihkan selection.
- Batas dapat diatur dengan `--undo-levels`/`--undo-max-chars` atau
  `:set undolevels=N`/`:set undomaxchars=N`; entri tertua dibuang lebih dulu
  bila batas terlampaui.
- Riwayat berbasis snapshot (teks penuh per langkah), dipilih daripada mesin
  delta karena lebih sederhana dan aman untuk semua operasi; anggaran memori
  membatasinya.

## File besar dan keamanan binary

- File lebih besar dari `--max-file-size` (default 10 MiB) ditolak sebelum
  dimuat ke buffer yang bisa ditulis; batas dapat diubah per run atau
  interaktif dengan `:set maxfilesize=SIZE`.
- **Snapshot satu deskriptor (0.5.1, diperketat 0.5.2):** setiap file dibuka
  sekali, metadata diambil dengan `fstat` pada deskriptor itu, dan byte dibaca
  lewat deskriptor yang sama. Saat batas aktif, paling banyak
  `maxfilesize + 1` byte diminta; terdeteksinya byte ekstra langsung menolak
  file. Setelah membaca, `fstat` dan path dicek lagi sehingga mutasi
  in-place, pemotongan, atau penggantian saat pemuatan ditolak alih-alih
  menghasilkan buffer/fingerprint campuran. Fingerprint dihitung dari metadata
  stat (termasuk permission/owner/group) dan byte yang benar-benar dibaca, dengan
  `fstat` sebelum/sesudah hashing; `--max-file-size 0`/`:set maxfilesize=0`
  berarti tanpa batas.
- File pada atau di atas setengah batas (atau 1.000.000 byte saat tanpa batas)
  tetap dibuka tetapi menampilkan pesan "Warning: large file"; simpan tetap
  berintegritas penuh.
- File berisi byte NUL (untuk encoding selain UTF-16/32) atau karakter kontrol
  C0/DEL terlarang setelah decoding ditolak sebagai binary dan tidak dibuka
  sebagai teks sumber. Binary UTF-8 tidak valid ditolak oleh decoding ketat.
  File yang ditolak tidak pernah diubah.

## Konfigurasi dan mode headless

- PyVim tidak pernah memuat config secara otomatis.
- `--config PATH` / `-u FILE` memuat file perintah Ex: UTF-8, satu command per
  baris, baris kosong diabaikan, `"` di awal karakter non-spasi memulai
  komentar, `:` di awal opsional. Command Ex valid (`set`, `:w`, dst.)
  dijalankan berurutan saat startup; command buruk atau gagal membatalkan
  startup dengan diagnostik terstruktur
  `config "<path>" line N (<command>): <reason>` dan exit 1. `:set`
  multi-token seperti `set number tabstop=99` divalidasi seluruhnya lebih dulu,
  jadi tidak ada perubahan state parsial saat gagal. Warning nonfatal (mis.
  `:!`) tidak menghentikan startup.
- `--clean` mengabaikan `--config`/`-u` (walaupun file tidak ada).
- `--cmd COMMAND` menjalankan command Ex tambahan setelah config dan sebelum UI;
  kegagalan dilaporkan sebagai `--cmd '<command>': <reason>` dengan exit 1.
- **Startup headless (0.5.1, diperketat 0.5.2):** command/config startup
  dijalankan langsung terhadap state editor sebelum objek UI dibuat, sehingga
  opsi seperti `set number`/`set nonumber` dan `set wrap` bekerja tanpa
  terminal. Jika command/config meminta keluar sebelum UI diperlukan (misalnya
  `pyvim input.txt --cmd '%s/old/new/g' --cmd w --cmd q`), PyVim tidak
  membangun aplikasi prompt_toolkit interaktif, sehingga tidak ada peringatan
  non-TTY atau inisialisasi terminal. Sesi interaktif tetap membuat UI lengkap
  dan melaporkan error terminal/runtime yang wajar.
- Tidak ada sistem plugin; `--noplugin` diterima untuk kompatibilitas dan
  didokumentasikan sebagai no-op.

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

- Regression suite v0.5.3 (250 tes) divalidasi di host Windows dengan Python
  3.15.2: 249 lulus, 1 dilewati (asersi mode-bit POSIX). Kompilasi sumber,
  `--version`, `--help`, `--cmd` (termasuk nilai berawalan `-` dan urutan
  `--cmd` berulang), serta layout Search Studio juga diuji lewat subprocess di
  perangkat Android arm64 (Python 3.15.3, memakai `launcher.py` dan vendor
  bundled). Selain itu zip.py memvalidasi struktur kedua varian ZIP.
- Asersi mode-bit POSIX (umask 077/022, permission file) dijaga
  `os.name == "posix"`; di host Windows tes tersebut dilewati. Di Windows tes
  tetap memverifikasi byte, file dibuat, dan `os.umask` tidak pernah dipanggil.
- Runtime menambah sekitar 30,5 MB (uncompressed) ke varian Built-in; ZIP
  sekitar 11,2 MB.
- Clipboard sistem bergantung pada tool clipboard yang tersedia di Android.
  Kalau `pyperclip` gagal, copy tetap masuk ke register internal dan paste
  `p`/`P` tetap bekerja.
- `/system` bersifat read-only, jadi launcher mengatur
  `PYTHONDONTWRITEBYTECODE=1`.
- `PYTHONNOUSERSITE=1` mencegah site-packages pengguna menimpa dependency
  yang dibundel.
- Modul ini tidak mengubah Faa Magisk Python, FaaDL, atau binary `vi`/`vim`
  bawaan ROM.

## Batasan yang diketahui

- Satu jendela/tampilan buffer; tidak ada split, tab, atau file tree.
- Tidak ada sistem plugin, mapping, abbreviation, atau macro.
- Config hanyalah daftar command Ex; tidak pernah auto-load dan tidak ada
  pencarian config per project.
- `:!` (shell command) tetap nonaktif. Substitute bersifat literal (tanpa regex
  atau delimiter escape). Tidak ada `:e!`; buka ulang file untuk reload.
- Search Studio melakukan pencarian literal non-overlapping (tanpa regex) dan
  hanya mengganti di buffer aktif; panel tertutup otomatis bila buffer aktif
  berpindah.
- Deteksi perubahan eksternal berjalan saat load/simpan (tanpa filesystem
  watcher) dan konservatif: perubahan mtime saja membatalkan `:w` sampai
  `:w!`. Masih ada jendela TOCTOU kecil antara cek akhir dan `os.replace`;
  PyVim tidak memakai advisory file locking.
- Pemuatan memakai satu deskriptor dengan cek identitas sebelum/sesudah, yang
  mendeteksi mutasi, pemotongan, dan penggantian di POSIX serta tulisan
  in-place di Windows. Di Windows, mengganti path saat file sedang dibuka bisa
  gagal dengan `PermissionError` di pihak eksternal alih-alih teramati PyVim;
  ini tidak bisa merusak buffer/fingerprint.
- Simpan atomik mempertahankan permission; ownership hanya dipertahankan
  best-effort di POSIX sebelum chmod (bisa gagal bila proses tidak berwenang).
  ACL, xattr, dan identitas hard-link tidak dipertahankan (inode pengganti
  baru). Di Windows ownership/ACL eksplisit file lama tidak disalin dan cek
  permission POSIX/umask tidak berlaku. Di Windows tidak ada fsync direktori
  induk portabel setelah `os.replace`; penggantian atomik NTFS dipakai, tetapi
  ketahanan terhadap mati listrik mendadak tidak diklaim.
- Kegagalan decode/binary/ukuran untuk file CLI mana pun membatalkan startup
  dengan exit 1 alih-alih melewati file itu; kegagalan `:e FILE` interaktif
  membiarkan buffer saat ini tetap terbuka dan menampilkan error di baris pesan.
- `--encoding` satu pengaturan untuk seluruh invokasi; perubahan encoding per
  buffer tidak didukung di UI.
- Riwayat undo menyimpan snapshot teks penuh dan dibatasi level/karakter;
  anggaran memori dihitung dari `max(len(before), len(after))` secara logis,
  bukan ukuran objek Python sebenarnya. Edit sangat besar bisa mengeluarkan
  riwayat lama lebih cepat dari perkiraan dan overhead aktual bisa melebihi
  batas logis.
- Deteksi binary heuristik (NUL/kontrol + decoding ketat): binary yang kebetulan
  UTF-8 valid dengan karakter printable bisa tetap terbuka, dan teks berisi
  escape ANSI mentah ditolak sebagai binary. Peringatan file besar bersifat
  advisory; batas keras ditegakkan saat buka/muat.
- Rekonsiliasi EOL terbatas dalam praktik (linear untuk baris berulang/kosong,
  rekursif gaya patience di tempat lain) tetapi tetap memakai daftar baris dan
  snapshot teks penuh di memori, begitu pula riwayat undo.
- Menyimpan ke path bersarang membuat direktori induk yang hilang otomatis,
  berbeda dari default Vim yang menolak.
- Syntax highlighting bergantung pada lexer Pygments; integrasi clipboard butuh
  `pyperclip` opsional.

## Troubleshooting

| Gejala | Solusi |
| --- | --- |
| `[PyVim] ERROR: runtime Python bundled tidak lengkap` | Reinstall ZIP Built-in; struktur runtime tidak utuh. |
| `[PyVim] ERROR: Python tidak ditemukan` (varian Single) | Pasang Faa Magisk Python atau Faa Python3 (salah satu), reboot, lalu jalankan lagi. |
| Installer memperingatkan ada dua modul Python | Nonaktifkan atau hapus salah satu; keduanya memasang `/system/bin/python3`. |
| `[PyVim] ERROR: dependency bundled ... tidak ditemukan` | Reinstall ZIP; folder vendor tidak lengkap. |
| `pyvim: not found` | Reboot setelah memasang modul; cek `ls -l /system/bin/pyvim`. |
| Copy berhasil tapi clipboard sistem kosong | Normal di sebagian perangkat; gunakan `p`/`P` dari register internal. |
| Editor terbuka tapi tombol tidak berfungsi | Pakai terminal/TTY sungguhan (`adb shell`, terminal emulator, atau root shell). |
| `cannot open '...': file is too large` | Naikkan `--max-file-size SIZE` atau `:set maxfilesize=SIZE`. |
| `cannot open '...': file changed or was replaced while being loaded` | File diubah proses lain saat dibuka; coba buka lagi. |
| `WARNING: file changed on disk` saat `:w` | Muat ulang atau paksa dengan `:w!` bila yakin. |
| Perangkat x86_64 | Varian Built-in belum didukung (runtime arm64); varian Single mengikuti modul Python luar. |
