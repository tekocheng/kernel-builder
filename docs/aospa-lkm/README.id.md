# Panduan Builder AOSPA Marble LKM

> [English](README.md) · **Bahasa Indonesia**

**Build AOSPA LKM** ([`.github/workflows/build-aospa-lkm.yml`](../../.github/workflows/build-aospa-lkm.yml)) adalah workflow mandiri khusus untuk **Paranoid Android (AOSPA)** di **Poco F5 / Redmi Note 12 Turbo (`marble` / `marblein`)**.

Alih-alih mengompilasi dan mem-flash full custom kernel (`Image` + AnyKernel3), workflow ini mengompilasi **loadable kernel module (`.ko`) dengan `vermagic` yang persis cocok** terhadap kernel tree stock AOSPA, sehingga kamu bisa tetap memakai kernel bawaan ROM AOSPA sambil menambahkan:

- **`kernelsu.ko`** — modul LKM KernelSU (mendukung 5 varian upstream atau build semua secara paralel).
- **`nomount.ko` + ZIP metamodule NoMount siap flash** — di-repack dari rilis resmi `maxsteeel/nomount` dengan `nomount.ko` khusus `marble` (file `.ko` GKI generik dihapus, `updateJson` dihapus agar tidak tertimpa update otomatis, dan ABI driver diverifikasi terhadap `NM_REQUIRED_VER`).

---

## Kapan Pakai AOSPA LKM vs Build Kernel Penuh?

| Kebutuhan | Workflow yang Dipilih | Catatan |
| --- | --- | --- |
| Tetap pakai kernel bawaan AOSPA, hanya tambah root KernelSU LKM dan/atau NoMount | **Build AOSPA LKM** (`build-aospa-lkm.yml`) | Build lebih cepat, tidak mengganti kernel ROM, vermagic cocok persis dengan `uname -r` stock. |
| Butuh SUSFS, Kconfig tambahan (`ntsync`, `bbr`, `mglru`), Droidspaces, atau menu multi-manager AK3 | **Build Kernel AOSPA** (`build-aospa.yml`) | Mengompilasi full kernel Image dalam paket AnyKernel3 ZIP (+ opsi GKI v4 `boot.img`). |

---

## Branch & Varian yang Didukung

Konfigurasi disimpan di [`config/aospa-lkm.json`](../../config/aospa-lkm.json) dan [`lkm/manifest.xml`](../../lkm/manifest.xml).

### Branch AOSPA (`source_branch`)
- `calcite` *(default)*
- `beryl`
- `vauxite`

Toolchain dikunci ke Google Android Clang **`clang-r596125`** (di-cache antar run) dengan opsi `ccache` 4 GB.

### Varian KernelSU (`ksu_variant`)

| Varian | Repositori Upstream | Branch Default | Output |
| --- | --- | --- | --- |
| `KernelSU-Official` *(default)* | `tiann/KernelSU` | `main` | Bundle `kernelsu.ko` (+ opsional ZIP NoMount) |
| `KernelSU-Next` | `KernelSU-Next/KernelSU-Next` | `dev` | Bundle `kernelsu.ko` (+ opsional ZIP NoMount) |
| `SukiSU-Nova` | `SukiSU-Nova/SukiSU-Nova` | `main` | Bundle `kernelsu.ko` (+ opsional ZIP NoMount) |
| `BakaSU` | `Baka-SU/BakaSU` | `main` | Bundle `kernelsu.ko` (+ opsional ZIP NoMount) |
| `KOWX712` | `KOWX712/KernelSU` | `master` | Bundle `kernelsu.ko` (+ opsional ZIP NoMount) |
| `NoMount-only` | *(tidak ada)* | — | Hanya `nomount.ko` + ZIP flashable `NoMount-marble-*.zip` (wajib `include_nomount=true`) |
| `All` | Semua 5 varian di atas | — | Menjalankan matrix paralel untuk seluruh 5 varian KernelSU + 1 file `NoMount-marble-*.zip` bersama |

> **Batasan:** `ksu_ref` tidak bisa diisi saat `ksu_variant` adalah `All` atau `NoMount-only`. `include_nomount` wajib `true` saat `ksu_variant` adalah `NoMount-only`.

---

## Daftar Input Workflow

| Input | Default | Keterangan |
| --- | --- | --- |
| `source_branch` | `calcite` | Branch source kernel/modules/devicetrees AOSPA Marble (`calcite`, `beryl`, `vauxite`). |
| `ksu_variant` | `KernelSU-Official` | Salah satu dari 5 varian KernelSU, `NoMount-only`, atau `All`. |
| `include_nomount` | `true` | Ikut kompilasi `nomount.ko` (`CONFIG_NOMOUNT=m`) dan repack ZIP metamodule NoMount siap flash. |
| `kernel_ref` | `""` | Opsional untuk menyamakan `vermagic` secara persis. Mendukung SHA commit kernel tunggal **atau** string lengkap `uname -r` AOSPA seperti `5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3` (otomatis checkout commit kernel, `-modules`, dan `-devicetrees` sekaligus). |
| `ksu_ref` | `""` | Opsional override commit, tag, atau branch KernelSU (kosong = default varian). |
| `nomount_ref` | `""` | Opsional override commit, tag, atau branch NoMount (kosong = terbaru dari `maxsteeel/nomount`). |
| `ccache` | `true` | Simpan cache `ccache` 4 GB antar run agar build ulang jauh lebih cepat. |
| `debug_mode` | `false` | Tetap upload `build-output.log`, `out/.config`, dan `build-info.txt` meskipun build sukses. |
| `draft_release` | `false` | Buat GitHub Release sebagai Draft (dan tahan pengiriman ke channel Telegram publik). |

---

## Cara Menjalankan Build

### Opsi 1 — Lewat GitHub Actions UI
1. Buka tab **Actions** → **Build AOSPA LKM** → **Run workflow**.
2. Pilih `source_branch` dan `ksu_variant`.
3. *(Disarankan jika HP memakai build AOSPA yang lebih lama)* Tempel hasil `uname -r` dari HP ke kolom `kernel_ref` agar `vermagic` modul persis sama dengan kernel yang sedang berjalan.
4. Klik **Run workflow**.

### Opsi 2 — Lewat GitHub CLI (`gh`)
```bash
gh workflow run build-aospa-lkm.yml -R tekocheng/kernel-builder \
  -f source_branch=calcite \
  -f ksu_variant=KernelSU-Official \
  -f include_nomount=true \
  -f kernel_ref=5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3
```

### Opsi 3 — Lewat Telegram Bot
- **Perintah langsung:**
  ```text
  /lkm ksu branch=calcite nomount=true ref=5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3
  ```
  Shortcut yang didukung: `ksu`, `ksu-next`, `sukisu`, `bakasu`, `kowx`, `nomount-only`, `all`. Tambahkan `draft` untuk membuat Draft Release.
- **Menu interaktif:** kirim `/build` lalu tap **AOSPA LKM**.
- **Cek kecocokan otomatis dari `uname -r`:** kirim `/compat <tempel uname -r HP>` — bot akan mencocokkan release LKM yang sudah ada, dan jika belum ada vermagic yang cocok, bot menampilkan tombol 1-tap untuk langsung menjalankan **Build AOSPA LKM**.

---

## Output Release & Cara Instalasi

Build yang sukses akan menerbitkan GitHub Release bertag `lkm-<branch>-r<run_number>` (dan muncul di tab filter **AOSPA LKM** pada Web Kernel Hub) berisi:

- **`kernelsu-lkm-<variant>-<branch>-r<run_number>.zip`** — arsip bundle berisi `kernelsu.ko`, `build-info.txt` (info `vermagic`, SHA-256, revisi commit, package/hash manager), `resolved-manifest.xml`, serta `nomount.ko` (bila aktif).
- **`NoMount-marble-*.zip`** — ZIP metamodule NoMount siap flash hasil repack dengan `lkm/nomount-android12-5.10.ko`.
- **`SHA256SUMS.txt`** — daftar checksum SHA-256 untuk seluruh asset.

### Cara Pasang `kernelsu.ko` (Root LKM)
> File `kernelsu-lkm-*.zip` **bukan** ZIP flashable AnyKernel3.

1. Ekstrak `kernelsu.ko` dari `kernelsu-lkm-<variant>-<branch>-r<run_number>.zip`.
2. Siapkan `init_boot.img` bawaan yang sesuai dengan versi ROM AOSPA yang terpasang.
3. Patch `init_boot.img` memakai aplikasi KernelSU Manager yang sesuai (pilih custom LKM / `kernelsu.ko`) atau via CLI `ksud boot-patch -b init_boot.img -m kernelsu.ko`.
4. Flash hasil patch lewat fastboot:
   ```bash
   fastboot flash init_boot patched_init_boot.img
   fastboot reboot
   ```

### Cara Pasang Metamodule NoMount
1. Pastikan KernelSU (mode LKM maupun GKI) sudah aktif di kernel AOSPA yang cocok.
2. Buka KernelSU Manager → tab **Modules** → **Install**, lalu pilih **`NoMount-marble-*.zip`**.
3. Reboot perangkat.

---

## Verifikasi Vermagic & Keamanan Otomatis

Setiap run menjalankan pemeriksaan otomatis melalui [`scripts/aospa_lkm.sh`](../../scripts/aospa_lkm.sh) dan [`scripts/lkm_repack_nomount.py`](../../scripts/lkm_repack_nomount.py):

1. **Checkout triple revisi otomatis**: jika `kernel_ref` berisi pola `<kernel>-m<modules>-d<dt>` (format standar `uname -r` AOSPA), ketiga repo (`sm8450`, `sm8450-modules`, `sm8450-devicetrees`) otomatis di-pin ke commit tersebut.
2. **Validasi ELF & Kconfig**: memastikan `CONFIG_KSU=m` / `CONFIG_NOMOUNT=m` aktif di `out/.config` dan header `\x7fELF` valid di setiap file `.ko`.
3. **Guard vermagic antar-modul**: membaca `vermagic` dari `kernelsu.ko` dan `nomount.ko`, lalu membatalkan build bila keduanya tidak identik.
4. **Cek ABI & integritas ZIP NoMount**: memvalidasi ABI driver terhadap `NM_REQUIRED_VER` di `customize.sh` upstream, menghapus `updateJson`, membuang `.ko` GKI generik yang tidak relevan, dan memverifikasi arsip ZIP hasil repack.
5. **Auto-Retry Watcher**: gangguan sementara runner GitHub atau error jaringan 5xx pada `Build AOSPA LKM` akan dicoba ulang otomatis oleh [`.github/workflows/auto-retry.yml`](../../.github/workflows/auto-retry.yml).

---

## Pemecahan Masalah

| Gejala / Error | Penyebab & Solusi |
| --- | --- |
| `insmod: failed to load ... Exec format error` / modul gagal dimuat saat boot | `vermagic` `.ko` tidak cocok dengan kernel yang berjalan di HP. Cek `uname -r` di HP lalu masukkan string lengkapnya ke `kernel_ref` (atau gunakan `/compat <uname>` di bot Telegram). |
| `Error: ksu_ref cannot be used when ksu_variant is All / NoMount-only` | Kosongkan `ksu_ref` saat memilih `All` atau `NoMount-only`, atau pilih satu varian KernelSU saja. |
| `Error: include_nomount must be true when ksu_variant is NoMount-only` | Biarkan `include_nomount=true` jika memilih `NoMount-only`. |
| Build gagal pada cek ABI NoMount (`NM_REQUIRED_VER`) | Template rilis upstream `maxsteeel/nomount` berubah mendahului/tertinggal dari source driver. Pin tag yang cocok lewat `nomount_ref` atau aktifkan `debug_mode=true` untuk memeriksa `build-output.log`. |
| Gagal flash `kernelsu-lkm-*.zip` di recovery | ZIP tersebut adalah arsip bundle berisi `kernelsu.ko` + metadata, bukan installer AnyKernel3. Ekstrak `kernelsu.ko` lalu patch `init_boot.img`. |
