# Kernel Builder untuk Poco F5 / Redmi Note 12 Turbo (`marble` / `marblein`)

> **Bahasa:** [English](README.md) | **Bahasa Indonesia**

[![Validate Builder](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml)
[![Check Updates](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml)
[![Device: marble / marblein](https://img.shields.io/badge/Device-Poco%20F5%20%28marble%29-success)](#daftar-rom--source-kernel)
[![Linux: 5.10 & 6.6](https://img.shields.io/badge/Linux-5.10%20%26%206.6%20GKI-informational)](#daftar-rom--source-kernel)
[![Core: Private](https://img.shields.io/badge/Core-Private%20%28All%20Rights%20Reserved%29-lightgrey)](#arsitektur-private-core)

Sistem build kernel, verifikasi otomatis, dan distribusi OTA via GitHub Actions untuk **Poco F5 / Redmi Note 12 Turbo** (`marble` / `marblein`, SM8450 / SM7475).

### Fitur Utama
- **10 Source Kernel ROM + LKM Stock AOSPA**: Paranoid Android (`AOSPA` serta modul LKM `kernelsu.ko` / `nomount.ko` cocok-vermagic dengan auto-deteksi KMI `android12`), Bianca Project (**AOSP Linux 6.6**), Evolution X (**Linux 6.6**), PixelOS (**Linux 6.6**), LineageOS, crDroid, InfinityX, Lunaris, `Bouquet` (AOSP), dan `Melt` (HyperOS).
- **Multi-Manager & Menu HDiffPatch Ringkas**: `KernelSU` (resmi), `KernelSU-Next`, `SukiSU-Nova`, `BakaSU`, dan `BreKSU` dalam format ZIP tunggal atau satu ZIP menu AnyKernel3 Vol+/Vol- (`KOWX712` juga didukung di AOSPA LKM).
- **Ekosistem Patch & Kconfig**: **SUSFS** (`stable` dengan auto-pin KernelSU resmi, atau `latest`), **NoMount**, **Droidspaces** (patch container aman-kABI), backport opsional (`ntsync` di `patches/optional/`), serta 28 preset Kconfig termasuk bundle 1-kata (`daily`, `gaming`, `winlator`, `container`, `otg_pro`).
- **Quality Gate, Auto-Backup & Provenance**: Penjaga rilis otomatis (budget partisi boot, verifikasi `.config`, guard KMI symvers, dan deteksi anomali ukuran/modul historis), backup ZIP restore otomatis saat flash pertama (`/sdcard/<device>-kernel-backup/restore-kernel-*.zip`), konfirmasi ganti versi mayor Linux (`5.10` / `6.6`), atestasi SLSA, dan SHA-256.
- **Siap Distribusi**: Web **KerneLab** PWA (`docs/index.html` + `manifest.webmanifest` + Service Worker network-first `sw.js`, dengan **Install Wizard** auto-match `uname -r`, **Release Compare**, **Build Stats**, tab **Tools & APKs** lengkap dengan kartu rilis KerneLab Android & root manager, QR code, dan CLI Composer), **Aplikasi Android Native KerneLab** pendamping ([`tekocheng/kernelab-releases`](https://github.com/tekocheng/kernelab-releases) — Kotlin + Jetpack Compose + engine Rust JNI/CLI 16 KB dengan mode Root/Shizuku/Basic, flasher & backup partisi A/B termasuk `vbmeta_system`, Live Charging Analyzer, Gaming Engines `fas-rs`/`AsoulOpt`, Hardware Tuner + 15s Bootloop Guard, Floating HUD, serta Admin Actions opsional), OTA in-app `ota.json`, serta bot Telegram + Channel Manager.

---

## Daftar ROM & Source Kernel

| Key / Varian | Sumber / Branch | Target ROM | Toolchain Default | Catatan |
| --- | --- | --- | --- | --- |
| `aospa-shadedark` | `aospa-shadedark/kernel_manifest` (`calcite-xiaomi-sm8450`) | Paranoid Android (Calcite) | `android-r596125` | Otomatis menyesuaikan format `uname` `-android12-calcite` dari upstream. |
| `aospa-lkm` | LKM AOSPA Stock (`calcite` / `beryl` / `vauxite`) | Kernel Bawaan AOSPA | Sesuai branch (`r596125` / `r510928`) | Kompilasi `kernelsu.ko` (5 varian / `All`) + ZIP metamodule NoMount. Lihat [`docs/aospa-lkm/README.id.md`](docs/aospa-lkm/README.id.md). |
| `evolutionx` | `Evolution-X-Devices/kernel_xiaomi_sm8450` (`cnb-6.6`) | Evolution X (Linux 6.6) | `android-r510928` | SUSFS `gki-android15-6.6` + perbaikan otomatis KCFI Full LTO. |
| `pixelos` | `tgiraud2007/android_kernel_xiaomi_sm8450-6.6` (`seventeen`) | PixelOS (Linux 6.6) | `android-r510928` | SUSFS `gki-android15-6.6` + modul & devicetree 6.6. |
| `bianca` | `nekoshirro/platform_kernel_xiaomi_marble` (`17-6.6`) | Bianca Project (AOSP 6.6) | `alchemist-24` | SUSFS `gki-android15-6.6` + `vendor/extra.config` + modul & devicetree 6.6. |
| `lineage` | `LineageOS/android_kernel_xiaomi_sm8450` (`lineage-24.0`) | Official LineageOS | `android-r596125` | Termasuk modul & devicetree `lineage-24.0`. |
| `crdroid` | `crdroidandroid/android_kernel_xiaomi_sm8450` (`17.0`) | crDroid AOSP (Linux 5.10) | `android-r596125` | Mendukung `source_ref=16.0-marble` untuk crDroid 12.x. |
| `infinityx` | `aosp-pablo/android_kernel_xiaomi_sm8450` (`17`) | InfinityX / AOSP | `android-r596125` | Termasuk modul & devicetree branch `17`. |
| `lunaris` | `dhanush281/android_kernel_xiaomi_sm8450` (`16.2`) | Lunaris AOSP | `android-r596125` | Backport 5.10.276 dengan adaptasi konteks SUSFS otomatis. |
| `bouquet` | `Pzqqt/android_kernel_xiaomi_marble` (`bouquet_ci`) | AOSP (`Pzqqt/AnyKernel3`) | `llvm-slim-23.1.8` | Menu Stock + KernelSU + SUSFS dengan Droidspaces bawaan. |
| `melt` | `Pzqqt/android_kernel_xiaomi_marble` (`melt-rebase-4LazyGoogle`) | HyperOS (`Pzqqt/AnyKernel3`) | `llvm-slim-23.1.8` | Khusus HyperOS (memakai arsip seed rilis `melt-seed`). |

> **Sesuaikan dengan ROM:** Flash kernel AOSP/LOS (termasuk `bouquet`) hanya di ROM berbasis AOSP/LOS, dan `melt` hanya di HyperOS. Cek output `uname -r` di **Install Wizard** Web Kernel Hub atau `/compat <uname -r>` di Telegram sebelum flash.

---

## Cara Flash, Auto-Backup, Hub & OTA

- **ZIP AnyKernel3 (Disarankan untuk penggunaan harian)**: Flash langsung via recovery atau aplikasi kernel flasher tanpa merusak metadata header boot asli ROM.
- **Backup Restore Otomatis saat Instalasi Pertama**: Saat pertama kali flash di atas kernel bawaan/lain, AnyKernel3 otomatis membackup kernel asli menjadi ZIP flashable siap pakai di `/sdcard/<device>-kernel-backup/restore-kernel-<device><slot>-<timestamp>.zip`.
- **Proteksi Versi Mayor, KernelSU LKM & Tweak Pasca-Boot**: Flash lintas seri mayor Linux (`5.10` ↔ `6.6`) mewajibkan konfirmasi **Vol+**. Build kernel otomatis menerapkan patch bypass CRC simbol `CONFIG_MODVERSIONS` ala Bouquet/Melt untuk LKM `kernelsu` dan `nomount` (`kernel/module.c` di Linux 5.10, `kernel/module/version.c` di Linux 6.6). Sebelum flashing, AnyKernel3 memeriksa `ramdisk.cpio` (termasuk ramdisk terkompresi) terhadap **KernelSU LKM** (`kernelsu.ko`): LKM yang kompatibel (`vermagic` sama, generasi GKI Android yang sama seperti `android12-5.10` / `android15-6.6`, atau LKM standar `android12-5.10` `clang 12.0.5` seperti KowSU/KernelSU resmi) dipertahankan dan otomatis melewati menu KSU/SUSFS bawaan sehingga hanya mengganti kernel Stock tanpa menghapus LKM, sedangkan LKM yang tidak cocok atau bentrok dengan ZIP single-variant GKI KSU otomatis di-uninstall dengan aman (mengembalikan `init.real` jika ada), serta memberi peringatan jika Magisk terdeteksi bersama KSU. Opsi tweak pasca-boot aman-KMI (`post_boot_tweaks=true`: MGLRU, TCP BBR, ZRAM tuning) serta skrip izin `/dev/ntsync` (`CONFIG_NTSYNC=y`) dikelola otomatis oleh installer.
- **Fastboot `boot.img` Opt-In**: Aktifkan `build_boot_img=true` jika perlu image fastboot GKI v4 header-only + `.sha256` di rilis GitHub.
- **Root Manager, SUSFS, NoMount & Bundle Kconfig**:
  - `kernelsu` (`tiann/KernelSU`), `kernelsu-next` (`pershoot/KernelSU-Next`), `sukisu-nova` (`SukiSU-Nova/SukiSU-Nova`), `bakasu` (`Baka-SU/BakaSU`), `breksu` (`rrr333nnn333/BreKSU`)
  - Bundle 1-kata: `daily` (`bbr + f2fs_compress + zstd + mglru`), `gaming` (`bbr + ntsync + gamepads + lz4 + uinput_uhid`), `winlator` (`ntsync + gamepads + uinput_uhid + lz4 + tmpfs_xattr`), `container` (`docker_lxc + overlayfs + tmpfs_xattr + bpf_jit + zram_writeback`), `otg_pro` (`ntfs3 + exfat + usb_serial + usb_eth + hid_gadget`), plus override `CONFIG_*` langsung.
- **In-App OTA (`ota.json`) & Web KerneLab**: Setiap rilis menerbitkan `ota.json` (Franco Kernel Manager, SmartPack, Horizon Kernel Flasher) dan memperbarui portal statis GitHub Pages **KerneLab** (`docs/index.html`, lengkap dengan badge `Verified` setelah lolos tes di perangkat).
- **Cek Kesehatan & Verifikasi di HP (`kb-check.sh`)**: Otomatis terpasang di `/sdcard/<device>-kernel-backup/kb-check.sh` (mendukung `--brief` untuk Telegram `/verify` dan `--doctor` pembersihan izin aman).

---

## Daftar Workflow GitHub Actions

| Kategori | Workflow | File | Fungsi |
| --- | --- | --- | --- |
| Build | **Build Kernel AOSPA** | `build-aospa.yml` | Builder mandiri AOSPA (`image-only`, `full`, `image-menu`, `uname_hash`). |
| Build | **Build AOSPA LKM** | `build-aospa-lkm.yml` | Kompilasi `kernelsu.ko` & metamodule NoMount cocok-vermagic AOSPA stock. |
| Build | **Build Kernel AOSP** | `build-aosp.yml` | Builder multi-ROM AOSP / LineageOS (Linux 5.10 & 6.6). |
| Build | **Build Kernel Custom** | `build-custom.yml` | Builder untuk repo Git atau manifest eksternal (`owner/repo#branch`). |
| Build | **Build Kernel Bouquet / Melt** | `build-pzqqt.yml` | Builder Pzqqt terpadu AOSP (`bouquet`) & HyperOS (`melt`). |
| Otomasi | **Smart Auto-Build** | `auto-build.yml` | Cek `git ls-remote` + deteksi risiko commit upstream; hanya build bila ada perubahan. |
| Otomasi | **Auto-Retry Watcher** | `auto-retry.yml` | Pemulihan otomatis 1× saat runner GitHub terputus atau OOM. |
| Guard / Preflight | **Pre-Flight Conflict Guard** | `preflight.yml` | Cek cepat ~60 dtk konflik patch, SUSFS & Kconfig tanpa kompilasi. |
| Guard / Preflight | **Fast Dry-Run** | `dry-run.yml` | Matriks cek patch & `olddefconfig` untuk 1 atau semua source sekaligus. |
| Guard / Preflight | **Compatibility Matrix** | `compat-matrix.yml` | Cek matriks kompatibilitas source & manager secara berkala/manual. |
| Guard / Preflight | **Test SUSFS Sandbox** | `test-susfs.yml` | Uji kombinasi patch SUSFS + manager tanpa build penuh. |
| Pemantauan | **Check SUSFS Stable Updates** | `check-updates.yml` | Auto-PR pin SUSFS/NoMount, deteksi risiko upstream, cek kesehatan manager, watchdog expired `CORE_REPO_TOKEN` & pelacak triple AOSPA LKM. |
| Pemantauan | **Weekly Upstream Digest** | `weekly-digest.yml` | Rekap mingguan rilis & commit upstream di Telegram tiap hari Minggu (opt-in). |
| Telegram / News | **Telegram Bot & News Feed** | [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact) | Repo publik terpisah untuk Cloudflare Worker Admin Bot (`bot/worker.js`, `deploy-bot.yml`) dan Telegram News Feed otomatis (`news-feed.yml`, `config/news-feeds.json`). |
| Telegram / Ops | **Promote Release** | `promote-release.yml` | Promosi rilis draft/beta yang sudah lolos tes ke channel publik tanpa rebuild. |
| Telegram / Ops | **Telegram Channel Manager** | `channel-manager.yml` | Pengelola pesan indeks rilis ter-pin, hapus slot, edit caption in-place & tarik darurat rilis `/yank` ([Panduan Ops](docs/operations/README.id.md)). |
| Telegram / Ops | **Reproduce Build** | `reproduce.yml` | Build ulang konfigurasi historis dari Release tag / Run ID (dengan override opsional). |
| Pemeliharaan | **Add Device / Source / Manager / Toolchain** | `add-device.yml`, `add-source.yml`, `add-manager.yml`, `update-toolchain.yml` | Onboarding & update toolchain otomatis via Auto-PR tervalidasi. |
| Pemeliharaan | **Clean Releases / Cleanup / State Backup** | `clean-releases.yml`, `cleanup.yml`, `state-backup.yml` | Pemangkasan rilis lama (melindungi `melt-seed` & `latest`), run/ccache harian, dan backup/restore mingguan terverifikasi SHA-256 untuk state internal ([Panduan Ops](docs/operations/README.id.md)). |
| CI | **Validate Builder** | `validate.yml` | Validasi skema, unit test, `shellcheck`, dan `actionlint`. |

---

<details id="arsitektur-private-core">
<summary><strong>Konfigurasi Pemilik, Secrets/Variables & Arsitektur Private Core</strong></summary>

### Arsitektur Private Core (`tekocheng/kernel-builder-core`)
Seluruh skrip otomasi dan logika build inti disimpan di repositori privat **`tekocheng/kernel-builder-core`** (`/scripts/` diabaikan oleh `.gitignore` di repo publik ini). Setiap job workflow memanggil `.github/actions/fetch-core` untuk memvalidasi repo pemilik (`tekocheng/kernel-builder`) dan mengunduh `./scripts/` memakai `secrets.CORE_REPO_TOKEN`. Fork eksternal atau PR tak tepercaya otomatis diblokir sebelum menjalankan skrip apa pun.

Di repositori publik ini, Web Kernel Hub menggunakan struktur modular ([`docs/app.js`](docs/app.js) + `docs/js/*.js`), sedangkan Bot Telegram dan News Feed berada di [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact).

### Secrets (Wajib & Opsional)
- `CORE_REPO_TOKEN` *(Wajib)* — Fine-grained PAT dengan izin `Contents: Read-only` khusus ke `tekocheng/kernel-builder-core`.
- `WORKFLOW_PR_TOKEN` *(Opsional)* — PAT dengan izin `Contents: write`, `Pull requests: write`, dan `Workflows: write` ke `tekocheng/kernel-builder` (diperlukan saat workflow Auto-PR `add-device.yml`, `add-manager.yml`, `add-source.yml`, atau `update-toolchain.yml` mem-push perubahan `.github/workflows/*.yml`; jika kosong jatuh ke `GITHUB_TOKEN`).
- `TELEGRAM_BOT_TOKEN` — Token Bot Telegram untuk notifikasi CI dan Cloudflare Bot.
- `TELEGRAM_CHAT_ID` — Channel/grup publik rilis ZIP (dipisah koma, opsional `:<topic_id>`).
- `TELEGRAM_ADMIN_CHAT_ID` *(Secret atau Variable)* — Chat admin pribadi untuk alert start/fail/tombol pemulihan 1-tap, pre-flight, auto-retry, dan preview draft.
- `TELEGRAM_TOPIC_ID` *(Secret atau Variable)* — `message_thread_id` forum default.

### Repository Variables Opsional
- **Core / Identitas**: `CORE_REPO`, `CORE_REF`, `KBUILD_BUILD_USER`, `KBUILD_BUILD_HOST`, `KERNEL_HUB_URL`.
- **Smart Auto-Build & LKM**: `AUTOBUILD_ENABLED`, `AUTOBUILD_SOURCES`, `AUTOBUILD_SOURCE`, `AUTOBUILD_MANAGER`, `AUTOBUILD_SUSFS`, `AUTOBUILD_NOMOUNT`, `AUTOBUILD_DROIDSPACES`, `AUTOBUILD_EXTRA_KCONFIG`, `AUTOBUILD_LTO`, `AUTOBUILD_UNAME_HASH`, `AUTOBUILD_BOOT_IMG`, `AUTOBUILD_POST_BOOT_TWEAKS`, `AUTOBUILD_PUBLISH`, `AUTOBUILD_PREFLIGHT_GUARD`, `AUTOBUILD_LKM_ENABLED` (`true` otomatis memicu draft `build-aospa-lkm.yml` saat `check-updates.yml` mendeteksi triple AOSPA baru).
- **Telegram & Channel Manager**: `TELEGRAM_NOTIFY_START`, `TELEGRAM_ADMIN_NOTIFY_SUCCESS`, `TELEGRAM_AUTO_PIN`, `TELEGRAM_PIN_MODE` (`index`/`latest`/`off`), `TELEGRAM_INDEX_TITLE`, `TELEGRAM_UNPIN_PREVIOUS`, `TELEGRAM_HASHTAGS`, `TELEGRAM_TOPIC_MAP`, `TELEGRAM_INLINE_BUTTONS` (rilis publik menampilkan tombol `Releases`/`OTA`/`Hub` tanpa emoji sementara `Run Logs`, `Promote to Public`, dan alert ops CI tetap privat khusus DM Admin), `TELEGRAM_SEND_ZIP`, `TELEGRAM_PROMOTE_ONLY`, `WEEKLY_DIGEST_ENABLED`. *(Variabel berita `NEWS_FEED_ENABLED`, `TELEGRAM_NEWS_CHAT_ID`, `TELEGRAM_NEWS_TOPIC_ID` berada di [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact).)*
- **Auto-Retry**: `AUTO_RETRY_ENABLED`, `AUTO_RETRY_FALLBACK_THIN`.

</details>

---

## Kredit

Kredit penuh milik developer dan proyek upstream berikut:

- **Source kernel**: [aospa-shadedark](https://github.com/aospa-shadedark) ([pa-gr](https://github.com/pa-gr)), [nekoshirro](https://github.com/nekoshirro), [LineageOS](https://github.com/LineageOS), [crdroidandroid](https://github.com/crdroidandroid), [aosp-pablo](https://github.com/aosp-pablo), [dhanush281](https://github.com/dhanush281), [Evolution-X-Devices](https://github.com/Evolution-X-Devices), [tgiraud2007](https://github.com/tgiraud2007), [Pzqqt](https://github.com/Pzqqt)
- **Root manager & patch**: [tiann/KernelSU](https://github.com/tiann/KernelSU), [pershoot/KernelSU-Next](https://github.com/pershoot/KernelSU-Next), [SukiSU-Nova](https://github.com/SukiSU-Nova/SukiSU-Nova), [Baka-SU](https://github.com/Baka-SU/BakaSU), [rrr333nnn333/BreKSU](https://github.com/rrr333nnn333/BreKSU), [KOWX712/KernelSU](https://github.com/KOWX712/KernelSU), [simonpunk/susfs4ksu](https://gitlab.com/simonpunk/susfs4ksu), [maxsteeel/nomount](https://github.com/maxsteeel/nomount), [ravindu644/Droidspaces-OSS](https://github.com/ravindu644/Droidspaces-OSS)
- **Toolchain & packaging**: [Google Android Clang prebuilts](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86), [Alchemist-LLVM](https://github.com/nekoshirro/Alchemist-LLVM), [LLVM Project](https://github.com/llvm/llvm-project), [kernel.org LLVM slim](https://cdn.kernel.org/pub/tools/llvm/files/), [osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3), [Pzqqt/AnyKernel3](https://github.com/Pzqqt/AnyKernel3), [sisong/HDiffPatch](https://github.com/sisong/HDiffPatch)
