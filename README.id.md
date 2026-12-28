# Kernel Builder (`marble` / `marblein`)

> **Bahasa:** [English](README.md) | **Bahasa Indonesia**

[![Validate Builder](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml)
[![Check Updates](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml)
[![Device: marble / marblein](https://img.shields.io/badge/Device-Poco%20F5%20%28marble%29-success)](#daftar-rom)
[![Linux: 5.10 & 6.6](https://img.shields.io/badge/Linux-5.10%20%26%206.6%20GKI-informational)](#daftar-rom)
[![Core: Private](https://img.shields.io/badge/Core-Private-lightgrey)](#private-core--konfigurasi)

Builder kernel, verifikasi, dan rilis OTA via GitHub Actions untuk **Poco F5 / Redmi Note 12 Turbo** (`marble` / `marblein`, SM8450 / SM7475).

- **Web Hub (Kuro PWA)**: `docs/index.html` (Install Wizard `uname -r`, Compare, Build Stats, Tools & APKs, CLI Composer)
- **Aplikasi Android**: [`tekocheng/kuro-releases`](https://github.com/tekocheng/kuro-releases) (flasher & backup A/B, mode Root/Shizuku/Basic)
- **Bot Telegram & News**: [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact)

## Daftar ROM

| Key | Sumber (`branch`) | ROM | Toolchain |
| --- | --- | --- | --- |
| `aospa-shadedark` | `aospa-shadedark/kernel_manifest` (`calcite-xiaomi-sm8450`) | Paranoid Android | `android-r596125` |
| `aospa-lkm` | LKM AOSPA stock (`calcite` / `beryl` / `vauxite`) | AOSPA stock ([panduan](docs/aospa-lkm/README.id.md)) | `r596125` / `r510928` |
| `evolutionx` | `Evolution-X-Devices/kernel_xiaomi_sm8450` (`cnb-6.6`) | Evolution X (6.6) | `android-r510928` |
| `pixelos` | `tgiraud2007/android_kernel_xiaomi_sm8450-6.6` (`seventeen`) | PixelOS (6.6) | `android-r510928` |
| `bianca` | `nekoshirro/platform_kernel_xiaomi_marble` (`17-6.6`) | Bianca Project (AOSP 6.6) | `alchemist-24` |
| `lineage` | `LineageOS/android_kernel_xiaomi_sm8450` (`lineage-24.0`) | LineageOS | `android-r596125` |
| `crdroid` | `crdroidandroid/android_kernel_xiaomi_sm8450` (`17.0`, atau `16.0-marble`) | crDroid (5.10) | `android-r596125` |
| `infinityx` | `aosp-pablo/android_kernel_xiaomi_sm8450` (`17`) | InfinityX / AOSP | `android-r596125` |
| `lunaris` | `dhanush281/android_kernel_xiaomi_sm8450` (`16.2`) | Lunaris AOSP | `android-r596125` |
| `bouquet` | `Pzqqt/android_kernel_xiaomi_marble` (`bouquet_ci`) | AOSP (`Pzqqt/AnyKernel3`) | `llvm-slim-23.1.8` |
| `melt` | `Pzqqt/android_kernel_xiaomi_marble` (`melt-rebase-4LazyGoogle`) | HyperOS (`Pzqqt/AnyKernel3`) | `llvm-slim-23.1.8` |

> Flash kernel AOSP/LOS (termasuk `bouquet`) hanya di ROM AOSP/LOS, dan `melt` hanya di HyperOS. Cek `uname -r` di Web Hub atau Telegram `/compat <uname -r>` dulu.

## Fitur & Cara Flash

- **ZIP AnyKernel3**: Flash via recovery atau kernel flasher. Flash pertama di atas kernel lain otomatis menyimpan ZIP restore di `/sdcard/<device>-kernel-backup/restore-kernel-*.zip`.
- **Proteksi**: Quality Gate sebelum rilis (ukuran boot, `.config`, KMI symvers, cek anomali), atestasi SLSA, SHA-256, dan konfirmasi Vol+ saat pindah `5.10` / `6.6`. KernelSU LKM yang kompatibel dipertahankan saat flash kernel Stock; LKM yang tidak cocok atau bentrok dihapus otomatis.
- **Root manager** (input `managers` dipisah koma, ZIP tunggal atau menu HDiffPatch Vol+/Vol-): `kernelsu`, `kernelsu-next`, `sukisu-nova`, `bakasu`, `breksu` (plus `KOWX712` untuk AOSPA LKM).
- **Patch & Kconfig**: SUSFS (`stable` ter-pin atau `latest`), NoMount, Droidspaces, backport opsional ([`patches/`](patches/README.id.md)), dan 28 preset termasuk 5 bundle (`daily`, `gaming`, `winlator`, `container`, `otg_pro`).
- **OTA & diagnostik**: Rilis menerbitkan `ota.json` dan memasang `/sdcard/<device>-kernel-backup/kb-check.sh` (`--brief`, `--doctor`).

## Workflow

| Grup | File | Fungsi |
| --- | --- | --- |
| Build | `build-aospa.yml`, `build-aospa-lkm.yml`, `build-aosp.yml`, `build-custom.yml`, `build-pzqqt.yml` | Build AOSPA, AOSPA LKM, AOSP/LOS, repo/manifest kustom, dan Bouquet/Melt |
| Otomasi | `auto-build.yml`, `auto-retry.yml` | Build saat upstream berubah ([panduan](docs/auto-build/README.id.md)) dan retry 1x saat OOM/crash |
| Pemeriksaan | `preflight.yml`, `dry-run.yml`, `compat-matrix.yml`, `test-susfs.yml`, `validate.yml` | Guard patch/Kconfig, dry-run matriks, sandbox SUSFS, validasi skema/lint CI |
| Pemantauan | `check-updates.yml`, `weekly-digest.yml` | Auto-PR SUSFS/NoMount harian, cek masa aktif token, pelacak AOSPA LKM, digest Minggu |
| Rilis & Ops | `promote-release.yml`, `channel-manager.yml`, `reproduce.yml` | Promosi draft, kelola indeks/yank Telegram ([panduan](docs/operations/README.id.md)), build ulang |
| Pemeliharaan | `add-device.yml`, `add-source.yml`, `add-manager.yml`, `update-toolchain.yml`, `clean-releases.yml`, `cleanup.yml`, `state-backup.yml` | Onboarding Auto-PR, pangkas rilis (menjaga `melt-seed` dan `latest`), cleanup, backup state |

## Private Core & Konfigurasi

<details id="arsitektur-private-core">
<summary><strong>Private core, secrets, dan repository variables</strong></summary>

Skrip build berada di repo privat **`tekocheng/kernel-builder-core`** (`/scripts/` di-ignore di sini). Setiap job menjalankan `.github/actions/fetch-core` untuk memvalidasi identitas repo dan mengambil skrip memakai `CORE_REPO_TOKEN`. `HDiffPatch v4.12.2` diverifikasi SHA-256 sesuai `config/runner.json` (`432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a`).

**Secrets**
- `CORE_REPO_TOKEN` (wajib): Fine-grained PAT (`Contents: Read-only`) ke `tekocheng/kernel-builder-core`.
- `WORKFLOW_PR_TOKEN` (opsional): PAT (`Contents`, `Pull requests`, `Workflows`: write) untuk edit workflow dari Auto-PR.
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_ADMIN_CHAT_ID`, `TELEGRAM_TOPIC_ID`: Post rilis, alert admin, dan routing topik forum.

**Variables**
- Core: `CORE_REPO`, `CORE_REF`, `KBUILD_BUILD_USER`, `KBUILD_BUILD_HOST`, `KERNEL_HUB_URL`.
- Auto-build & LKM: `AUTOBUILD_ENABLED`, `AUTOBUILD_SOURCES`, `AUTOBUILD_SOURCE`, `AUTOBUILD_MANAGER`, `AUTOBUILD_SUSFS`, `AUTOBUILD_NOMOUNT`, `AUTOBUILD_DROIDSPACES`, `AUTOBUILD_EXTRA_KCONFIG`, `AUTOBUILD_LTO`, `AUTOBUILD_UNAME_HASH`, `AUTOBUILD_POST_BOOT_TWEAKS`, `AUTOBUILD_PUBLISH`, `AUTOBUILD_PREFLIGHT_GUARD`, `AUTOBUILD_LKM_ENABLED`.
- Telegram & retry: `TELEGRAM_NOTIFY_START`, `TELEGRAM_ADMIN_NOTIFY_SUCCESS`, `TELEGRAM_AUTO_PIN`, `TELEGRAM_PIN_MODE`, `TELEGRAM_INDEX_TITLE`, `TELEGRAM_UNPIN_PREVIOUS`, `TELEGRAM_HASHTAGS`, `TELEGRAM_TOPIC_MAP`, `TELEGRAM_INLINE_BUTTONS`, `TELEGRAM_SEND_ZIP`, `TELEGRAM_PROMOTE_ONLY`, `WEEKLY_DIGEST_ENABLED`, `AUTO_RETRY_ENABLED`, `AUTO_RETRY_FALLBACK_THIN`.

Variabel news feed berada di [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact).

</details>

## Kredit

- **Source kernel**: [aospa-shadedark](https://github.com/aospa-shadedark) ([pa-gr](https://github.com/pa-gr)), [nekoshirro](https://github.com/nekoshirro), [LineageOS](https://github.com/LineageOS), [crdroidandroid](https://github.com/crdroidandroid), [aosp-pablo](https://github.com/aosp-pablo), [dhanush281](https://github.com/dhanush281), [Evolution-X-Devices](https://github.com/Evolution-X-Devices), [tgiraud2007](https://github.com/tgiraud2007), [Pzqqt](https://github.com/Pzqqt)
- **Root & patch**: [tiann/KernelSU](https://github.com/tiann/KernelSU), [pershoot/KernelSU-Next](https://github.com/pershoot/KernelSU-Next), [SukiSU-Nova](https://github.com/SukiSU-Nova/SukiSU-Nova), [Baka-SU](https://github.com/Baka-SU/BakaSU), [rrr333nnn333/BreKSU](https://github.com/rrr333nnn333/BreKSU), [KOWX712/KernelSU](https://github.com/KOWX712/KernelSU), [simonpunk/susfs4ksu](https://gitlab.com/simonpunk/susfs4ksu), [maxsteeel/nomount](https://github.com/maxsteeel/nomount), [ravindu644/Droidspaces-OSS](https://github.com/ravindu644/Droidspaces-OSS)
- **Toolchain & packaging**: [Android Clang](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86), [Alchemist-LLVM](https://github.com/nekoshirro/Alchemist-LLVM), [LLVM](https://github.com/llvm/llvm-project), [kernel.org LLVM slim](https://cdn.kernel.org/pub/tools/llvm/files/), [osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3), [Pzqqt/AnyKernel3](https://github.com/Pzqqt/AnyKernel3), [sisong/HDiffPatch](https://github.com/sisong/HDiffPatch)
