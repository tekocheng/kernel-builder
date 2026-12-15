# Kernel Builder untuk Poco F5 / Redmi Note 12 Turbo (`marble` / `marblein`)

> **Bahasa:** [English](README.md) | **Bahasa Indonesia**

[![Validate Builder](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml)
[![Check Updates](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml)
[![Device: marble / marblein](https://img.shields.io/badge/Device-Poco%20F5%20%28marble%29-success)](#sumber-kernel-yang-tersedia)
[![Linux: 5.10 & 6.6](https://img.shields.io/badge/Linux-5.10%20%26%206.6%20GKI-informational)](#sumber-kernel-yang-tersedia)
[![License: WTFPL](https://img.shields.io/badge/License-WTFPL-blue.svg)](LICENSE)

Builder kernel GitHub Actions serba ada untuk **Poco F5 / Redmi Note 12 Turbo** (`marble` / `marblein`, SM8450 / SM7475) — mudah dikembangkan ke perangkat Android lain lewat `config/devices/*.env`.

### Fitur Utama
- **9 Tree ROM Siap Build**: Paranoid Android (`AOSPA`), Evolution X (**Linux 6.6**), PixelOS (**Linux 6.6**), LineageOS, crDroid, InfinityX, Lunaris, `Bouquet` (AOSP), dan `Melt` (HyperOS) — ditambah **Build Kernel Custom** untuk repo Git atau repo manifest apa pun.
- **4 Root Manager + Menu Multi-Manager Tombol Volume**: `KernelSU` (resmi), `KernelSU-Next`, `SukiSU-Nova`, dan `BakaSU` — bisa build ZIP tunggal atau gabungkan Stock + banyak manager + SUSFS dalam satu ZIP menu interaktif **HDiffPatch** yang ringkas.
- **Ekosistem Patch Bawaan & Pre-Flight Guard**: **SUSFS** (`stable` dengan pin otomatis KernelSU resmi, atau `latest`), **NoMount**, **Droidspaces** (patch container aman-kABI), **28 preset Kconfig & bundle 1-kata** (`daily`, `gaming`, `winlator`, `container`, `otg_pro`, `bbr`, `ntsync`, `mglru`, `ntfs3`, `gamepads`, `uinput_uhid`, `usb_eth`, `hid_gadget`, `docker_lxc`, `cifs_smb`, `usb_serial`, ...), `patches/optional/` berbasis config (`config/optional-patches.json`), `patches/` lokal, serta **Pre-Flight Conflict Guard** tanpa kompilasi (~60 detik via `preflight.yml`, juga otomatis di `auto-build.yml`) untuk cek konflik Kconfig, patch, dan SUSFS sebelum build.
- **Siap Distribusi ke Pengguna**: **In-App OTA `ota.json`** otomatis (Franco Kernel Manager / SmartPack / Horizon Kernel Flasher), **Web Kernel Hub** (`docs/index.html` dengan **Install Wizard** auto-match `uname -r`, **Release Compare berdampingan**, **grafik SVG Build Stats**, **Interactive Build Composer**, badge fitur, link filter, & QR code untuk GitHub Pages 1-klik), **SLSA Build Provenance Attestations** (`actions/attest@v4`), **fastboot `boot.img` GKI v4 opt-in**, **KMI & ZIP Size Auto-Diff + Changelog Antar-Rilis**, checksum SHA-256, notifikasi Telegram (tombol inline, routing topik per-source, alert ops khusus admin), serta **Smart Auto-Build** opsional.
- **Onboarding Multi-Device & Proteksi Private Core**: Workflow Auto-PR 1-klik untuk **Template Multi-Device** (`add-device.yml` dengan profil SM8450/SM8550/SM8650/GKI 6.6), **Sumber Kernel** (`add-source.yml`), **Root Manager** (`add-manager.yml`), dan **Toolchain** (`update-toolchain.yml`), didukung **Private Core Repo & Anti-Fork Guard** (`.github/actions/fetch-core`) yang menyimpan `scripts/` di repositori privat (`tekocheng/kernel-builder-core`) dan mengambilnya hanya saat runtime CI.
- **CI Cepat & Tangguh**: `ccache` 4 GB terpisah per-toolchain + wrapper cache/thread ThinLTO aktif, **Auto-Retry Watcher** (`auto-retry.yml` saat runner terputus), **Pembersihan Rilis Per-Source** (`clean-releases.yml`), **Fast Dry-Run Compatibility Matrix (mode `all`)**, **Reproduce 1-Klik** (`reproduce.yml`), pembersih disk paralel `rmz`, swapfile hingga 24 GB (+ zram) & proteksi OOM runner, perbaikan otomatis Full LTO + KCFI 6.6, serta 550+ pengujian unit/skema/lint otomatis.

---

## Konfigurasi Cepat

Atur fitur wajib dan opsional melalui **Settings → Secrets and variables → Actions** tanpa perlu mengedit kode:

1. *(Wajib — Private Core Repo)* Di menu **Secrets**, tambahkan `CORE_REPO_TOKEN` — Fine-grained PAT dengan izin **Contents: Read-only** khusus repositori privat core (`tekocheng/kernel-builder-core`). Opsional atur **Variables** `CORE_REPO` (`owner/repo`) dan `CORE_REF` (default `main`) jika memakai repo/branch core lain.
2. *(Opsional — Identitas Build Kustom)* Di menu **Variables**, tambahkan:
   - `KBUILD_BUILD_USER` — nama user di `/proc/version` (mis. `namamu`, menimpa default `marble.env` & source).
   - `KBUILD_BUILD_HOST` — nama host build kamu (mis. `build-host`).
3. *(Opsional — Pengiriman Telegram)* Di menu **Secrets**, tambahkan `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (channel/chat publik untuk rilis ZIP; mendukung daftar dipisah koma dan format `chat_id:topic_id`), dan `TELEGRAM_ADMIN_CHAT_ID` (chat admin pribadi untuk alert ops, pre-flight, auto-retry, dan DM start/gagal build).
4. *(Opsional — Smart Auto-Build)* Di menu **Variables**, set `AUTOBUILD_ENABLED=true` (dan opsional `AUTOBUILD_SOURCES=aospa-shadedark,evolutionx,lineage`, `AUTOBUILD_MANAGER`, `AUTOBUILD_SUSFS`, `AUTOBUILD_NOMOUNT`, `AUTOBUILD_DROIDSPACES`, `AUTOBUILD_EXTRA_KCONFIG`, `AUTOBUILD_LTO`, `AUTOBUILD_UNAME_HASH`, `AUTOBUILD_BOOT_IMG`, `AUTOBUILD_POST_BOOT_TWEAKS`, `AUTOBUILD_PREFLIGHT_GUARD`, `AUTOBUILD_PUBLISH`).
5. *(Opsional — Web Kernel Hub)* Aktifkan **Settings → Pages → Source: Deploy from a branch (`main` / `/docs`)** untuk menerbitkan portal rilis & OTA tanpa maintenance dengan **Latest per ROM**, **Install Wizard (`uname -r` matcher)**, **Release Compare**, **Interactive Build Composer**, **Build Stats**, **badge fitur**, **tautan filter bagikan**, **QR code**, dan **Trees & Presets** (opsional set `vars.KERNEL_HUB_URL` untuk tombol `[Hub]` di Telegram).
6. *(Wajib untuk HyperOS Melt)* Upload file seed `Melt*.zip` / `Glow*.zip` ke sebuah Release terpublikasi bertag `melt-seed` di repo kamu (`build-pzqqt.yml` otomatis mengambilnya).
7. Buka tab **Actions**, pilih workflow di bawah ini, lalu klik **Run workflow**.

---

## Workflow Mana yang Harus Dipilih?

| Kebutuhan | Workflow | File | Keunggulan |
| --- | --- | --- | --- |
| Paranoid Android (`aospa-shadedark`) | **Build Kernel AOSPA** | `build-aospa.yml` | Workflow mandiri khusus AOSPA dengan format `uname` resmi AOSPA (toggle `uname_hash`), multi-manager `image-menu`, modul techpack `full`, dan `boot.img`. |
| Modul LKM AOSPA stock (`kernelsu.ko` & `nomount.ko`) | **Build AOSPA LKM** | `build-aospa-lkm.yml` | Kompilasi KernelSU LKM (5 varian atau `All`) dan/atau ZIP metamodule NoMount siap flash dengan `vermagic` cocok untuk kernel bawaan AOSPA (mendukung pin triple `uname -r`). Lihat [`docs/aospa-lkm/README.id.md`](docs/aospa-lkm/README.id.md). |
| Evolution X 6.6, PixelOS 6.6, LineageOS, crDroid, InfinityX, Lunaris | **Build Kernel AOSP** | `build-aosp.yml` | Workflow khusus AOSP/LineageOS dengan multi-manager `image-menu`, modul techpack `full`, pilihan toolchain, LTO, `uname_run_id`, dan `boot.img`. |
| Repo Git kernel eksternal atau repo manifest apa pun | **Build Kernel Custom** | `build-custom.yml` | Arahkan ke `owner/repo#branch` dengan pipeline patch, Kconfig, menu, dan OTA lengkap. |
| Pzqqt `Bouquet` (AOSP) atau `Melt` (HyperOS) | **Build Kernel Bouquet / Melt** | `build-pzqqt.yml` | Builder Pzqqt terpadu dengan menu Stock + KernelSU + SUSFS, auto-deteksi `melt-seed`, pilihan toolchain, dan toggle `uname_hash`. |
| Update harian otomatis hanya saat upstream berubah | **Smart Auto-Build** | `auto-build.yml` | Cek sidik jari `git ls-remote` tanpa clone; dilewati dalam ~15 detik jika tak berubah, langsung build + terbitkan `ota.json` jika ada update. Lihat [`docs/auto-build/README.id.md`](docs/auto-build/README.id.md). |
| Cek cepat patch & defconfig (satu atau matriks paralel `all`) | **Fast Dry-Run (Patch & Config Check)** | `dry-run.yml` | Uji satu source atau semua 7 source sekaligus (`kernel_source=all`), terapkan patch + `olddefconfig` + audit, hasilkan tabel matriks PASS/FAIL + ringkasan Telegram opsional. |
| Guard pre-flight patch, SUSFS & Kconfig tanpa kompilasi (~60 dtk) | **Pre-Flight Conflict Guard** | `preflight.yml` | Cek cepat Kconfig, patch lokal/opsional, dan kompatibilitas SUSFS via sparse-checkout; juga jalan otomatis di `auto-build.yml` dan Telegram `/preflight`. |
| Build ulang rilis atau run lama dalam 1 klik | **Reproduce Build** | `reproduce.yml` | Masukkan tag Release atau Run ID (plus override opsional) untuk otomatis menjalankan workflow yang persis sama via `reproduce.json`. |
| Tambah perangkat Android baru dari template SoC | **Add Device (Auto-PR)** | `add-device.yml` | Membuat `config/devices/<codename>.env` dari `config/device-templates.json` (SM8450/SM8550/SM8650/GKI 6.6/single-defconfig), menyinkronkan workflow, Bot `DEVICES`, dan Hub, lalu membuka PR. |
| Probe & tambahkan sumber kernel ROM baru | **Add Kernel Source (Auto-PR)** | `add-source.yml` | Deteksi otomatis Linux 5.10/6.6, mode defconfig, branch SUSFS, toolchain, dan repo modul/DT; memperbarui `config/sources.json`, workflow (termasuk `preflight.yml`), dan Bot; lalu membuka PR. |
| Tambah root manager baru | **Add Root Manager (Auto-PR)** | `add-manager.yml` | Menambahkan manager ke `config/managers.json`, menyinkronkan toggle workflow & Bot, memvalidasi, lalu membuka PR. |
| Update toolchain dengan PR terverifikasi SHA-256 | **Update Toolchain (Auto-PR)** | `update-toolchain.yml` | Cek rilis upstream terbaru, hitung SHA-256 arsip, jalankan `validate.py` + unit test, lalu buka PR siap merge. |
| Pemantauan kesehatan upstream, manager & patch *(harian)* | **Check SUSFS Stable Updates** | `check-updates.yml` | Pantau pin `susfs4ksu` (dengan Auto-PR), toolchain upstream, source, ke-4 root manager, dan uji konflik `patches/` + `patches/optional/`. |
| Ringkasan mingguan channel *(Minggu, opt-in)* | **Weekly Upstream Digest** | `weekly-digest.yml` | Kirim rekap rilis mingguan, commit upstream tiap ROM, dan status manager/SUSFS ke Telegram (aktifkan jadwal via `vars.WEEKLY_DIGEST_ENABLED=true`). |
| Penjaga CI *(otomatis saat push/PR)* | **Validate Builder** | `validate.yml` | Mengambil `scripts/` dari private core, lalu menjalankan `scripts/validate.py`, 550+ unit test, `bash -n`, `shellcheck`, dan `actionlint` terverifikasi SHA-256. |
| Pemulihan otomatis saat runner OOM / terputus *(otomatis)* | **Auto-Retry Watcher** | `auto-retry.yml` | Mendeteksi crash komunikasi runner GitHub dan mencoba ulang 1× otomatis (notifikasi Telegram khusus admin; matikan via `vars.AUTO_RETRY_ENABLED=false`). |
| Bersihkan Release lama kecuali versi latest & `melt-seed` | **Clean Releases (Keep Latest & Melt-Seed)** | `clean-releases.yml` | Menghapus GitHub Release & Git tag lama sambil selalu melindungi `melt-seed`, `latest`, dan draft; mendukung mode `per-source` (sisakan terbaru per ROM) atau `global-latest` (sisakan 1 Latest global saja) + preview `dry_run`. |
| Pembersihan run & cache *(harian)* | **Cleanup** | `cleanup.yml` | Bersihkan workflow run lama dan pangkas entri `ccache` usang sambil menjaga cache toolchain tetap aman. |

---

## Cara Kerja Tahapan Build

Setiap workflow membagi kompilasi ke dalam step Actions yang terpisah agar error langsung terlihat jelas:

### `image-only` dan `full` (AOSPA, AOSP, Custom, Smart Auto-Build)
1. **Prepare & Fetch**: menghasilkan `plan.env`, memasang paket host, clone kernel tree (depth 10 untuk changelog otomatis; paralel untuk repo manifest), dan mengekstrak/memverifikasi toolchain.
2. **Patch NoMount** *(dilewati jika `nomount=none` atau `builtin_nomount=true`)*: menjalankan skrip setup NoMount dan memverifikasi `CONFIG_NOMOUNT=y` tetap aktif.
3. **Patch Droidspaces** *(dilewati kecuali `droidspaces=true`)*: menerapkan relokasi padding GKI kABI (`scripts/apply_droidspaces.py`) dan mengaktifkan opsi container aman-ABI (`CONFIG_SYSVIPC`, `CONFIG_POSIX_MQUEUE`, `CONFIG_IPC_NS`, `CONFIG_PID_NS`, `CONFIG_DEVTMPFS`, `CONFIG_USER_NS`, NAT66/UFW/Fail2ban/tmpfs ACL). Bouquet dan Melt sudah menyertakan Droidspaces dari upstream.
4. **Patch SUSFS** *(dilewati jika `susfs=none`)*: mengambil `susfs4ksu`, menjalankan `scripts/apply_susfs_compat.py` bila backport upstream bergeser, dan menerapkan patch SUSFS kernel + manager.
5. **Build Kernel**: mengompilasi `Image` (plus DTB dan 17 modul techpack SM8450 pada mode `full`), mengemas ZIP AnyKernel3 (dan opsional `boot.img` GKI v4 jika `build_boot_img=true`), menulis `build-manifest.json` + `reproduce.json` + `kernel-audit.json` + `build-stats.json`, serta menampilkan tabel GitHub Step Summary.

### `image-menu` (AOSPA, AOSP & Custom)
1. **Prepare & Fetch** → **Patch NoMount** → **Patch Droidspaces** → **Build Kernel (Stock)** (`Image` dasar `CONFIG_KSU=n`).
2. **Build Per-Manager** *(hanya untuk manager yang dicentang)*: build varian `<Manager>` polos dan `<Manager> + SUSFS` secara berurutan lalu menghitung diff biner HDiffPatch terverifikasi SHA-1 (`bs_patches/*.p`).
3. **Kemas ZIP Menu & Metadata**: menggabungkan Stock `Image` + `bs_patches/*.p` + `anykernel-patch.sh` (pemilih Vol+ / Vol- di recovery atau aplikasi flasher) menjadi satu ZIP ringkas.

### Pzqqt `Bouquet / Melt` (`build-pzqqt.yml`)
1. Menentukan default varian, channel `susfs` (`latest`, `stable`, atau `none`) dari `config/patch.json`, `toolchain` pilihan (default `llvm-slim-23.1.7`), dan HDiffPatch dari `config/runner.json`.
2. Mengompilasi Stock + modul, KernelSU polos (`ksu_ref`), dan opsional KernelSU + SUSFS (auto-pin `tiann/KernelSU` resmi saat `susfs=stable` dan `ksu_ref=main`, menerapkan ulang `patches/` secara bersih antar-varian, dan memverifikasi `CONFIG_KSU` / `CONFIG_KSU_SUSFS` pasca-`olddefconfig`).
3. Mengemas `Bouquet-Kernel-*.zip` (`Pzqqt/AnyKernel3@Marble-Bouquet`) atau `Glow-Kernel-*.zip` (`Pzqqt/AnyKernel3@Marble-Melt`, mengambil seed langsung dari `.zip` yang di-upload di Release `melt-seed` repo kamu).

---

## Sumber Kernel yang Tersedia

### Preset AOSP / LineageOS (`config/sources.json`)

| Key | Repository / Branch | Fetch | Target ROM | Toolchain Default (`auto`) | Catatan |
| --- | --- | --- | --- | --- | --- |
| `aospa-shadedark` | `aospa-shadedark/kernel_manifest` (`calcite-xiaomi-sm8450`) | `manifest` | Paranoid Android (Calcite) | `android-r596125` | Melewati clang/gcc bawaan manifest; memakai toolchain pilihan. |
| `infinityx` | `aosp-pablo/android_kernel_xiaomi_sm8450` (`17`) | `git` | InfinityX / AOSP | `android-r596125` | Termasuk modul & devicetree branch `17`. |
| `lineage` | `LineageOS/android_kernel_xiaomi_sm8450` (`lineage-24.0`) | `git` | Official LineageOS | `android-r596125` | Termasuk modul & devicetree `lineage-24.0`. |
| `crdroid` | `crdroidandroid/android_kernel_xiaomi_sm8450` (`17.0`) | `git` | crDroid AOSP (Linux 5.10) | `android-r596125` | Modul/DT di `16.0-marble`; `source_ref=16.0-marble` untuk crDroid 12.x. |
| `lunaris` | `dhanush281/android_kernel_xiaomi_sm8450` (`5.10.276`) | `git` | Lunaris AOSP | `android-r596125` | Backport 5.10.276 (`apply_susfs_compat.py` menangani konteks SUSFS). |
| `evolutionx` | `Evolution-X-Devices/kernel_xiaomi_sm8450` (`cnb-6.6`) | `git` | Evolution X (Linux 6.6) | `android-r510928` | `susfs_branch: gki-android15-6.6`; uname stock `kleaf@build-host` & `-android15-8-g<sha>-4k`; perbaikan otomatis KCFI Full LTO. |
| `pixelos` | `tgiraud2007/android_kernel_xiaomi_sm8450-6.6` (`seventeen`) | `git` | PixelOS (Linux 6.6) | `android-r510928` | `susfs_branch: gki-android15-6.6`; uname stock `kleaf@build-host` & `-android15-8-g<sha>-4k`; perbaikan otomatis KCFI Full LTO; termasuk modul & DT 6.6 `seventeen`. |

### Sumber Pzqqt (`build-pzqqt.yml`)

| Varian | Repository / Branch | Packaging | Target ROM | Toolchain |
| --- | --- | --- | --- | --- |
| `bouquet` | `Pzqqt/android_kernel_xiaomi_marble` (`bouquet_ci`) | `Pzqqt/AnyKernel3` (`Marble-Bouquet`, DTB + modul) | AOSP | `llvm-slim-23.1.7` |
| `melt` | `Pzqqt/android_kernel_xiaomi_marble` (`melt-rebase-4LazyGoogle`) | `Pzqqt/AnyKernel3` (`Marble-Melt`, modul + DTB) via `melt-seed` | HyperOS | `llvm-slim-23.1.7` |

> **Sesuaikan dengan ROM kamu:** Flash kernel AOSP/LOS (termasuk `bouquet`) hanya di ROM berbasis AOSP/LOS, dan `melt` hanya di HyperOS.

---

## Compiler Toolchain (`config/toolchains.json`)

| Key | Sumber | Verifikasi | `max_jobs` | Catatan |
| --- | --- | --- | --- | --- |
| `android-r510928` | Google AOSP `android15-release` (`clang-r510928`, Clang 18.0.0) | Sparse Git checkout | `auto` | Compiler resmi Android 15 GKI 6.6; default untuk `evolutionx` dan `pixelos`. |
| `android-r596125` *(default)* | Google AOSP `main-kernel` (`clang-r596125`) | Sparse Git checkout | `auto` | Default untuk AOSPA, LineageOS, crDroid, InfinityX, dan Lunaris. |
| `android-r614150` | Google AOSP `main-kernel` (`clang-r614150`, Clang 23.0.1) | Sparse Git checkout | `auto` | Toolchain AOSP Clang 23 lebih baru; opsional via dropdown. |
| `llvm-23.1.7` | Rilis GitHub `llvm/llvm-project` (`23.1.7`) | SHA-256 terpin | `2` | Job dibatasi agar aman di RAM runner 16 GB. |
| `llvm-slim-23.1.7` | `mirrors.edge.kernel.org` slim LLVM `23.1.7` | SHA-256 terpin | `2` | Arsip lebih kecil khusus kernel; default untuk Bouquet & Melt. |

---

## Root Manager, Patch, Preset Kconfig & Format Output

- **Manager (`config/managers.json`)**:
  - `kernelsu` (`tiann/KernelSU`, `main`) — KernelSU Resmi.
  - `kernelsu-next` (`pershoot/KernelSU-Next`, `dev-susfs`) — KSU_SUSFS bawaan sisi manager.
  - `sukisu-nova` (`SukiSU-Nova/SukiSU-Nova`, `main`; otomatis pindah ke `builtin` saat SUSFS aktif).
  - `bakasu` (`Baka-SU/BakaSU`, `main`) — KSU_SUSFS bawaan sisi manager.
- **SUSFS (`config/patch.json`)**: `none`, `latest` (ujung branch `gki-android12-5.10` atau `gki-android15-6.6`), atau `stable` (commit terpin per-branch di `config/patch.json` dengan auto-pin commit KernelSU resmi pada varian SUSFS).
- **NoMount (`config/patch.json`)**: `none`, `dev`, atau `stable` (`v2.3.1`). Otomatis dilewati untuk source yang memiliki `builtin_nomount: true`.
- **Droidspaces (`scripts/apply_droidspaces.py`)**: Patch container GKI aman-kABI opt-in (`droidspaces=true`).
- **Extra Kconfig (`config/kconfig-presets.json` & `scripts/apply_extra_kconfig.py`)**: 23 preset singkat tervalidasi, **5 meta-bundle 1-kata**, plus override mentah `CONFIG_NAME=y|n|m|<int>|"<str>"` yang diterapkan sebelum `olddefconfig` dan diverifikasi sesudahnya (`--verify`):
  - **Bundle 1-Kata**: `daily` (`bbr + f2fs_compress + zstd + mglru`), `gaming` (`bbr + ntsync + gamepads + lz4 + uinput_uhid`), `winlator` (`ntsync + gamepads + uinput_uhid + lz4 + tmpfs_xattr`), `container` (`docker_lxc + overlayfs + tmpfs_xattr + bpf_jit + zram_writeback`), `otg_pro` (`ntfs3 + exfat + usb_serial + usb_eth + hid_gadget`)
  - **Jaringan & VPN**: `bbr`, `westwood`, `wireguard`, `bpf_jit`, `ttl_hl`
  - **Filesystem, Memori & ZRAM**: `mglru`, `ntfs3`, `exfat`, `erofs`, `lz4`, `zstd`, `f2fs_compress`, `zram_writeback`, `tmpfs_xattr`, `overlayfs`, `cifs_smb`
  - **Gaming, Container & OTG**: `ntsync` (driver `/dev/ntsync` via `config/optional-patches.json` + `scripts/apply_optional_patches.py`), `gamepads` (Xbox / Sony DualShock & DualSense / Nintendo Switch), `uinput_uhid` (HID virtual scrcpy / Moonlight), `hid_gadget` (USB HID / NetHunter), `docker_lxc`, `usb_serial` (CH341 / CP210x / FTDI / PL2303), `usb_eth` (CDC/NCM/RNDIS/RTL8152/AX88179)
- **Patch Kustom & Opsional ([patches/README.id.md](patches/README.id.md))**: Letakkan file `.patch` di `patches/common/` atau `patches/<source_key>/` agar diterapkan otomatis, atau daftarkan backport opt-in di `config/optional-patches.json` di bawah `patches/optional/`. `check-updates.yml` menjalankan `scripts/check_patch_conflicts.py` tiap hari untuk mendeteksi konflik upstream lebih awal.
- **In-App OTA (`scripts/generate_ota_json.py`)**: Setiap GitHub Release otomatis mengunggah `ota.json` (dan `ota-*.json` per-varian untuk rilis multi-ZIP) yang kompatibel dengan **Franco Kernel Manager**, **SmartPack-Kernel Manager**, dan **Horizon Kernel Flasher**.
- **Fastboot `boot.img` Opt-In (`scripts/make_boot_img.py`)**: Aktifkan `build_boot_img=true` di workflow build mana pun untuk ikut membuat `boot.img` AOSP **GKI v4** header-only + `.sha256` (tanpa ramdisk; cocok untuk perangkat GKI 2.0 seperti `marble`). Untuk flash harian lintas ROM, **AnyKernel3 ZIP tetap lebih disarankan** karena mempertahankan metadata header boot asli ROM kamu.

---

## Kecepatan, Cache, Keandalan & Provenance

- **Turbo `ccache` (4 GB + Pisah Per-Toolchain)**: `ccache` berukuran `4G` dengan `CCACHE_BASEDIR`, `CCACHE_SLOPPINESS=file_macro,time_macros,include_file_mtime,include_file_ctime`, kompresi zstd (`compression_level=6`), dan key cache per-toolchain `ccache-v2-...-<toolchain>-...` sehingga ganti toolchain tidak merusak cache compiler lain.
- **Pemaksimal Disk Runner & Proteksi OOM (`.github/actions/runner-setup`)**: Menggunakan penghapusan paralel `rmz` (`config/runner.json`) untuk membersihkan SDK/toolcache tak terpakai (`.NET`, Android SDK, Haskell, CodeQL, Boost, Swift, browser), menyiapkan swapfile hingga 24 GB (`20 GB` ThinLTO / `24 GB` Full LTO / `8 GB` no-LTO, memprioritaskan `zram0`), dan melindungi proses runner GitHub (`oom_score_adj = -1000`).
- **Perbaikan Full LTO + KCFI pada Linux 6.6**: `scripts/apply_kcfi_full_lto.py` otomatis memindahkan `cpu_replace_ttbr1()` arm64 ke out-of-line saat `lto=full` + `CONFIG_CFI_CLANG=y` untuk mencegah error linker Clang.
- **Unduhan Terverifikasi Checksum**: Semua URL toolchain dan `HDiffPatch v4.12.2` (`432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a`, diatur di `config/runner.json`) diverifikasi SHA-256 sebelum diekstrak.
- **Preset `uname_run_id` Fleksibel**: `auto` (default source: bersih di GKI 6.6, `-ab<run_id>` di 5.10), `ab`, `dirty`, `run`, `date`, `off`, atau teks kustom.
- **Backup Restore ZIP Otomatis saat Instalasi Pertama, Tweak Pasca-Boot Opt-In, KMI Guard & Hard-Block Ganti Versi Mayor**: Saat instalasi pertama di atas kernel bawaan/lain, `ak3/anykernel.sh` dan `ak3/anykernel-patch.sh` otomatis mengemas kernel asli kamu menjadi ZIP flashable siap pakai **`/sdcard/<device>-kernel-backup/restore-kernel-<device><slot>-<timestamp>.zip`** (seperti Melt/Bouquet — tinggal flash langsung di Recovery atau aplikasi kernel flasher tanpa fastboot/PC, dan otomatis dilewati jika HP sudah memakai kernel dari builder ini atau backup sudah ada). Installer juga mewajibkan konfirmasi **Vol+** sebelum flash lintas seri mayor Linux (`5.10 -> 6.6`), otomatis menyertakan skrip izin NTSYNC saat `CONFIG_NTSYNC=y`, serta menyediakan pilihan **Vol+/Vol-** tweak pasca-boot 100% aman-KMI (MGLRU, TCP BBR, ZRAM `zstd`/`lz4` di `/data/adb/service.d/kb-tweaks.sh`) secara opt-in lewat **`post_boot_tweaks=true`** saat build (default `false`; otomatis dibersihkan saat restore atau pindah kernel tanpa fitur tersebut). Build `image-menu` multi-varian juga menjalankan `scripts/check_kmi_symvers.py` untuk menandai perubahan CRC simbol ekspor antara Stock dan varian KSU/SUSFS.
- **Shared Release Action, SLSA Attestations, Release Diff & Changelog Antar-Rilis**: Semua 5 workflow build memakai `.github/actions/publish-release/action.yml` untuk menandatangani output ZIP/`boot.img` dengan **SLSA Build Provenance** (`actions/attest@v4`, bisa diverifikasi via `gh attestation verify`), menghasilkan `ota.json`, membandingkan ukuran `Image`, jumlah `.ko`/DTB, dan flag `.config` utama terhadap rilis sebelumnya, serta menyertakan changelog commit kernel antar-rilis (`scripts/diff_release_audit.py`). Setiap build juga menulis `build-manifest.json`, `build-info.txt`, `reproduce.json` (dipakai `reproduce.yml`), `kernel-audit.json`, `build-stats.json`, `kernel-changelog.txt`, dan `.sha256`.

---

## Notifikasi & Bot Telegram

Tambahkan secrets berikut di GitHub untuk menerima notifikasi saat build mulai serta ringkasan saat build selesai (beserta ZIP siap flash selama ukurannya ≤ 50 MB):
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID` *(channel publik atau chat untuk rilis ZIP sukses; mendukung daftar dipisah koma; tambahkan `:<topic_id>` seperti `-1001234567890:42` untuk topik forum supergroup)*
- `TELEGRAM_ADMIN_CHAT_ID` *(secret atau variable opsional — mengarahkan alert `Build started`, `Build failed`, `Build cancelled`, `preflight`, `auto-retry`, `check-updates`, `dry-run`, dan admin `weekly-digest` ke chat admin pribadi, ditambah DM ringkas saat build selesai sukses tanpa upload ulang ZIP; `preflight` dan `auto-retry` mewajibkan `TELEGRAM_ADMIN_CHAT_ID` dan menolak fallback ke `TELEGRAM_CHAT_ID` publik)*
- `TELEGRAM_TOPIC_ID` *(secret atau repository variable opsional untuk `message_thread_id` forum default)*

Repository variables opsional:
- `TELEGRAM_NOTIFY_START` — set ke `false` untuk mematikan notifikasi `Build started` saat build workflow baru dimulai (default `true`).
- `TELEGRAM_ADMIN_NOTIFY_SUCCESS` — set ke `false` untuk mematikan DM pribadi ke `TELEGRAM_ADMIN_CHAT_ID` saat build selesai sukses (default `true`).
- `WEEKLY_DIGEST_ENABLED` — set ke `true` untuk mengaktifkan post otomatis **Weekly Upstream Digest** tiap hari Minggu di Telegram (default `false`).
- `TELEGRAM_AUTO_PIN` — otomatis silent-pin pesan build sukses terbaru di Telegram (default `true`; set `false` untuk mematikan).
- `TELEGRAM_PIN_MODE` — atur mode pin pesan channel saat rilis dipromosikan: `index` (pelihara 1 pesan indeks rilis aktif per ROM/manager, default), `latest` (pin file rilis terbaru), atau `off`.
- `TELEGRAM_INDEX_TITLE` — judul kustom untuk pesan indeks channel ter-pin yang dikelola oleh `telegram_channel_manager.py`.
- `TELEGRAM_UNPIN_PREVIOUS` — set ke `true` untuk otomatis unpin pesan rilis lama (non-indeks) saat mempromosikan rilis yang lebih baru (default `false`).
- `TELEGRAM_HASHTAGS` — tambahkan 1 baris hashtag filter ROM/fitur (mis. `#marble #aospa #ksu #susfs #ntsync`) di akhir caption build sukses (default `true`; set `false` untuk mematikan).
- `TELEGRAM_TOPIC_MAP` — arahkan tiap source ke topik forum berbeda (mis. `aospa-shadedark=12,evolutionx=34,melt=56,bouquet=78`).
- `TELEGRAM_INLINE_BUTTONS` — set ke `false` untuk menonaktifkan tombol URL inline (`[Releases]` / `[Hub]` / `[Run Logs]`) pada DM admin & notifikasi start/gagal (post channel publik tidak pernah menyertakan tombol link GitHub/Hub; default `true`).
- `KERNEL_HUB_URL` — URL GitHub Pages Kernel Hub kamu agar tombol `[Hub]` muncul.
- `TELEGRAM_SEND_ZIP=false` — kirim pesan teks saja tanpa mengunggah file ZIP.
- `TELEGRAM_PROMOTE_ONLY` — set ke `true` untuk menahan ZIP awal semua build di DM Admin dengan tombol otomatis **Promote to Public** (default `false`: mengikuti `draft_release=true` per build).
- `AUTO_RETRY_ENABLED` / `AUTO_RETRY_FALLBACK_THIN` — atur pemulihan otomatis saat runner terputus/OOM (`auto-retry.yml`; keduanya default `true`; set `AUTO_RETRY_FALLBACK_THIN=false` agar retry tetap memakai `lto=full`).

> Ingin menjalankan build (mendukung `device=`), cek `/preflight`, `/diff`, `/dryrun`, kelola `/queue`, lakukan `/rollback`, cek `/latest` release, `/rebuild`, pantau `/status`, cek `/id`, dan `/cancel` run langsung dari Telegram? Lihat bot Cloudflare Workers gratis & stateless di [`bot/README.id.md`](bot/README.id.md) ([English](bot/README.md)) — auto-deploy memakai `CLOUDFLARE_API_TOKEN` (secret), `CLOUDFLARE_ACCOUNT_ID`, dan opsional `CLOUDFLARE_WORKER_NAME`.

---

## Maintenance & Pengujian Lokal

### Arsitektur Private Core Repo (`scripts/`)
Seluruh skrip build dan otomasi (`scripts/*` dan `scripts/lib/*`) disimpan di repositori privat **`tekocheng/kernel-builder-core`** dan di-gitignore pada repo publik ini (`/scripts/`). Setiap workflow menjalankan `.github/actions/fetch-core` tepat setelah checkout untuk memverifikasi kepemilikan repo dan mengambil `./scripts/` memakai `secrets.CORE_REPO_TOKEN`. `scripts/create_auto_pr.sh` juga secara eksplisit menolak staging path `scripts/` atau `.private-core/` ke dalam Auto-PR publik.

### Update SUSFS Stable
`check-updates.yml` otomatis mendeteksi rilis stable `simonpunk/susfs4ksu` terbaru dan membuka/memperbarui PR untuk `config/patch.json` (aktifkan **Allow GitHub Actions to create and approve pull requests** di *Settings → Actions → General*). Update manual cukup mengedit `config/patch.json`.

### Menambah Perangkat, Sumber Kernel, Root Manager, atau Toolchain
1. **Perangkat baru**: jalankan **Actions → Add Device (Auto-PR)** (`add-device.yml`) lalu pilih template SoC dari `config/device-templates.json` (`sm8450-gki-5.10`, `sm8550-gki-5.15`, `sm8650-gki-6.1`, `generic-gki-6.6`, atau `single-defconfig`) — otomatis membuat `config/devices/<codename>.env`, menyinkronkan dropdown workflow, Bot `DEVICES`, dan Hub, memvalidasi, lalu membuka PR.
2. **Sumber kernel, root manager, atau toolchain baru**: jalankan **Add Kernel Source (Auto-PR)** (`add-source.yml`), **Add Root Manager (Auto-PR)** (`add-manager.yml`), atau **Update Toolchain (Auto-PR)** (`update-toolchain.yml`), atau edit `config/*.json` langsung.
3. **Pengujian lokal**: salin `scripts/` dari clone lokal `kernel-builder-core` ke repo ini (otomatis diabaikan Git), lalu jalankan validasi sebelum push:

```bash
cp -a ../kernel-builder-core/scripts ./scripts
python3 scripts/validate.py
python3 -m unittest discover -s tests -v
node --check bot/worker.js docs/app.js
bash -n scripts/*.sh scripts/lib/*.sh
shellcheck -x -S warning -e SC2154 scripts/*.sh
```

---

## Masalah Umum & Solusi Cepat

| Yang terlihat di log | Penyebab & Solusi |
| --- | --- |
| `CORE_REPO_TOKEN is missing` / `Unauthorized fork detected` | `.github/actions/fetch-core` melindungi skrip build di private core. Pastikan workflow berjalan di repositori upstream resmi dengan Fine-grained PAT (`Contents: Read-only` ke `kernel-builder-core`) tersimpan di `secrets.CORE_REPO_TOKEN`. |
| `Unable to fetch ... @ ...` | Salah ketik branch, tag, atau commit. Periksa kembali `source_ref`, `manager_ref`, atau `ksu_ref`. |
| `SUSFS ... patch does not apply` | Backport upstream bergeser dari konteks GKI. Jalankan `preflight.yml` untuk cek hunk yang konflik, pastikan `susfs_compat_fixup` aktif (`scripts/apply_susfs_compat.py`), atau beralih ke `susfs=stable` (yang juga mem-pin KernelSU resmi). |
| `undefined symbol: __kcfi_typeid_idmap_cpu_replace_ttbr1` | Masalah simbol inline Clang Full LTO + KCFI di 6.6. Ditangani otomatis oleh `scripts/apply_kcfi_full_lto.py`, atau pindah ke `lto=thin`. |
| `CONFIG_NOMOUNT=y did not stay enabled` | `olddefconfig` menjatuhkan NoMount. Pastikan patch NoMount mendukung tree kernel tersebut. |
| Runner OOM / terhenti saat `lto=full` | Linker melebihi kapasitas RAM + swap runner. Beralih ke `lto=thin` (atau biarkan `auto-retry.yml` auto-fallback). |
| `config/devices/marble.env` missing | Pastikan `config/devices/marble.env` (atau `.conf`) ter-track di Git dan tidak di-ignore. |

---

## Kredit

Repositori ini mengotomatisasi dan menghubungkan karya para developer dan proyek di bawah ini. Kredit penuh milik penulis aslinya:

- **Sumber kernel**:
  - [aospa-shadedark](https://github.com/aospa-shadedark) (dengan tooling [pa-gr](https://github.com/pa-gr))
  - [LineageOS](https://github.com/LineageOS)
  - [crdroidandroid](https://github.com/crdroidandroid)
  - [aosp-pablo](https://github.com/aosp-pablo)
  - [dhanush281](https://github.com/dhanush281)
  - [Evolution-X-Devices](https://github.com/Evolution-X-Devices)
  - [tgiraud2007](https://github.com/tgiraud2007)
  - [Pzqqt](https://github.com/Pzqqt)
- **Root manager & patch kernel**:
  - [tiann/KernelSU](https://github.com/tiann/KernelSU)
  - [pershoot/KernelSU-Next](https://github.com/pershoot/KernelSU-Next)
  - [SukiSU-Nova/SukiSU-Nova](https://github.com/SukiSU-Nova/SukiSU-Nova)
  - [Baka-SU/BakaSU](https://github.com/Baka-SU/BakaSU)
  - [simonpunk/susfs4ksu](https://gitlab.com/simonpunk/susfs4ksu)
  - [maxsteeel/nomount](https://github.com/maxsteeel/nomount)
  - [ravindu644/Droidspaces-OSS](https://github.com/ravindu644/Droidspaces-OSS)
- **Toolchain & packaging**:
  - [Google Android Clang prebuilts](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86)
  - [LLVM Project](https://github.com/llvm/llvm-project) & [kernel.org LLVM slim](https://mirrors.edge.kernel.org/pub/tools/llvm/files/)
  - [osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3) & [Pzqqt/AnyKernel3](https://github.com/Pzqqt/AnyKernel3)
  - [sisong/HDiffPatch](https://github.com/sisong/HDiffPatch)
