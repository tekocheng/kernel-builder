# Kernel Builder (`marble` / `marblein`)

> **Language:** **English** | [Bahasa Indonesia](README.id.md)

[![Validate Builder](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml)
[![Check Updates](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml)
[![Device: marble / marblein](https://img.shields.io/badge/Device-Poco%20F5%20%28marble%29-success)](#supported-roms)
[![Linux: 5.10 & 6.6](https://img.shields.io/badge/Linux-5.10%20%26%206.6%20GKI-informational)](#supported-roms)
[![Core: Private](https://img.shields.io/badge/Core-Private-lightgrey)](#private-core--configuration)

GitHub Actions kernel builder, verifier, and OTA publisher for **Poco F5 / Redmi Note 12 Turbo** (`marble` / `marblein`, SM8450 / SM7475).

- **Web Hub (Kuro PWA)**: `docs/index.html` (`uname -r` Install Wizard, Release Compare, Build Stats, Tools & APKs, CLI Composer)
- **Android App**: [`tekocheng/kuro-releases`](https://github.com/tekocheng/kuro-releases) (A/B flasher & backup, Root/Shizuku/Basic)
- **Telegram Bot & News**: [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact)

## Supported ROMs

| Key | Source (`branch`) | ROM | Toolchain |
| --- | --- | --- | --- |
| `aospa-shadedark` | `aospa-shadedark/kernel_manifest` (`calcite-xiaomi-sm8450`) | Paranoid Android | `android-r596125` |
| `aospa-lkm` | Stock AOSPA LKM (`calcite` / `beryl` / `vauxite`) | Stock AOSPA ([docs](docs/aospa-lkm/README.md)) | `r596125` / `r510928` |
| `evolutionx` | `Evolution-X-Devices/kernel_xiaomi_sm8450` (`cnb-6.6`) | Evolution X (6.6) | `android-r510928` |
| `pixelos` | `tgiraud2007/android_kernel_xiaomi_sm8450-6.6` (`seventeen`) | PixelOS (6.6) | `android-r510928` |
| `bianca` | `nekoshirro/platform_kernel_xiaomi_marble` (`17-6.6`) | Bianca Project (AOSP 6.6) | `alchemist-24` |
| `lineage` | `LineageOS/android_kernel_xiaomi_sm8450` (`lineage-24.0`) | LineageOS | `android-r596125` |
| `crdroid` | `crdroidandroid/android_kernel_xiaomi_sm8450` (`17.0`, or `16.0-marble`) | crDroid (5.10) | `android-r596125` |
| `infinityx` | `aosp-pablo/android_kernel_xiaomi_sm8450` (`17`) | InfinityX / AOSP | `android-r596125` |
| `lunaris` | `dhanush281/android_kernel_xiaomi_sm8450` (`16.2`) | Lunaris AOSP | `android-r596125` |
| `bouquet` | `Pzqqt/android_kernel_xiaomi_marble` (`bouquet_ci`) | AOSP (`Pzqqt/AnyKernel3`) | `llvm-slim-23.1.8` |
| `melt` | `Pzqqt/android_kernel_xiaomi_marble` (`melt-rebase-4LazyGoogle`) | HyperOS (`Pzqqt/AnyKernel3`) | `llvm-slim-23.1.8` |

> Flash AOSP/LOS kernels (including `bouquet`) only on AOSP/LOS ROMs, and `melt` only on HyperOS. Check `uname -r` in the Web Hub or Telegram `/compat <uname -r>` first.

## Features & Flashing

- **AnyKernel3 ZIP**: Flash in recovery or a kernel flasher. First flash over another kernel saves a restore ZIP at `/sdcard/<device>-kernel-backup/restore-kernel-*.zip`.
- **Safety checks**: Pre-publish Quality Gate (boot size, `.config`, KMI symvers, anomaly check), SLSA provenance, SHA-256, and Vol+ confirmation when crossing `5.10` / `6.6`. Existing compatible KernelSU LKMs are preserved when flashing Stock; incompatible or conflicting ones are removed safely.
- **Root managers** (comma-separated `managers` input, single or HDiffPatch Vol+/Vol- menu ZIP): `kernelsu`, `kernelsu-next`, `sukisu-nova`, `bakasu`, `breksu` (plus `KOWX712` for AOSPA LKM).
- **Patches & Kconfig**: SUSFS (`stable` pinned or `latest`), NoMount, Droidspaces, optional backports ([`patches/`](patches/README.md)), and 28 presets including 5 bundles (`daily`, `gaming`, `winlator`, `container`, `otg_pro`).
- **OTA & diagnostics**: Publishes `ota.json` on every release and installs `/sdcard/<device>-kernel-backup/kb-check.sh` (`--brief`, `--doctor`).

## Workflows

| Group | Files | Purpose |
| --- | --- | --- |
| Build | `build-aospa.yml`, `build-aospa-lkm.yml`, `build-aosp.yml`, `build-custom.yml`, `build-pzqqt.yml` | AOSPA, AOSPA LKM, AOSP/LOS, custom repo/manifest, and Bouquet/Melt builds |
| Automation | `auto-build.yml`, `auto-retry.yml` | Upstream change builds ([docs](docs/auto-build/README.md)) and 1x OOM/crash retry |
| Checks | `preflight.yml`, `dry-run.yml`, `compat-matrix.yml`, `test-susfs.yml`, `validate.yml` | Patch/Kconfig guards, dry-run matrix, SUSFS sandbox, schema/lint CI |
| Monitoring | `check-updates.yml`, `weekly-digest.yml` | Daily SUSFS/NoMount Auto-PRs, token expiry check, AOSPA LKM tracker, Sunday digest |
| Release & Ops | `promote-release.yml`, `channel-manager.yml`, `reproduce.yml` | Promote drafts, manage Telegram index/yank ([docs](docs/operations/README.md)), rerun builds |
| Maintenance | `add-device.yml`, `add-source.yml`, `add-manager.yml`, `update-toolchain.yml`, `clean-releases.yml`, `cleanup.yml`, `state-backup.yml` | Auto-PR onboarding, release pruning (keeps `melt-seed` and `latest`), cleanup, state backup |

## Private Core & Configuration

<details id="private-core-architecture">
<summary><strong>Private core, secrets, and repository variables</strong></summary>

Build scripts live in private repo **`tekocheng/kernel-builder-core`** (`/scripts/` is ignored here). Each job runs `.github/actions/fetch-core` to verify the repo identity and pull scripts using `CORE_REPO_TOKEN`. `HDiffPatch v4.12.2` is SHA-256 verified against `config/runner.json` (`432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a`).

**Secrets**
- `CORE_REPO_TOKEN` (required): Fine-grained PAT (`Contents: Read-only`) on `tekocheng/kernel-builder-core`.
- `WORKFLOW_PR_TOKEN` (optional): PAT (`Contents`, `Pull requests`, `Workflows`: write) for Auto-PR workflow edits.
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_ADMIN_CHAT_ID`, `TELEGRAM_TOPIC_ID`: Release posts, admin alerts, and forum thread routing.

**Variables**
- Core: `CORE_REPO`, `CORE_REF`, `KBUILD_BUILD_USER`, `KBUILD_BUILD_HOST`, `KERNEL_HUB_URL`.
- Auto-build & LKM: `AUTOBUILD_ENABLED`, `AUTOBUILD_SOURCES`, `AUTOBUILD_SOURCE`, `AUTOBUILD_MANAGER`, `AUTOBUILD_SUSFS`, `AUTOBUILD_NOMOUNT`, `AUTOBUILD_DROIDSPACES`, `AUTOBUILD_EXTRA_KCONFIG`, `AUTOBUILD_LTO`, `AUTOBUILD_UNAME_HASH`, `AUTOBUILD_POST_BOOT_TWEAKS`, `AUTOBUILD_PUBLISH`, `AUTOBUILD_PREFLIGHT_GUARD`, `AUTOBUILD_LKM_ENABLED`.
- Telegram & retry: `TELEGRAM_NOTIFY_START`, `TELEGRAM_ADMIN_NOTIFY_SUCCESS`, `TELEGRAM_AUTO_PIN`, `TELEGRAM_PIN_MODE`, `TELEGRAM_INDEX_TITLE`, `TELEGRAM_UNPIN_PREVIOUS`, `TELEGRAM_HASHTAGS`, `TELEGRAM_TOPIC_MAP`, `TELEGRAM_INLINE_BUTTONS`, `TELEGRAM_SEND_ZIP`, `TELEGRAM_PROMOTE_ONLY`, `WEEKLY_DIGEST_ENABLED`, `AUTO_RETRY_ENABLED`, `AUTO_RETRY_FALLBACK_THIN`.

News feed variables live in [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact).

</details>

## Credits

- **Kernel trees**: [aospa-shadedark](https://github.com/aospa-shadedark) ([pa-gr](https://github.com/pa-gr)), [nekoshirro](https://github.com/nekoshirro), [LineageOS](https://github.com/LineageOS), [crdroidandroid](https://github.com/crdroidandroid), [aosp-pablo](https://github.com/aosp-pablo), [dhanush281](https://github.com/dhanush281), [Evolution-X-Devices](https://github.com/Evolution-X-Devices), [tgiraud2007](https://github.com/tgiraud2007), [Pzqqt](https://github.com/Pzqqt)
- **Root & patches**: [tiann/KernelSU](https://github.com/tiann/KernelSU), [pershoot/KernelSU-Next](https://github.com/pershoot/KernelSU-Next), [SukiSU-Nova](https://github.com/SukiSU-Nova/SukiSU-Nova), [Baka-SU](https://github.com/Baka-SU/BakaSU), [rrr333nnn333/BreKSU](https://github.com/rrr333nnn333/BreKSU), [KOWX712/KernelSU](https://github.com/KOWX712/KernelSU), [simonpunk/susfs4ksu](https://gitlab.com/simonpunk/susfs4ksu), [maxsteeel/nomount](https://github.com/maxsteeel/nomount), [ravindu644/Droidspaces-OSS](https://github.com/ravindu644/Droidspaces-OSS)
- **Toolchains & packaging**: [Android Clang](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86), [Alchemist-LLVM](https://github.com/nekoshirro/Alchemist-LLVM), [LLVM](https://github.com/llvm/llvm-project), [kernel.org LLVM slim](https://cdn.kernel.org/pub/tools/llvm/files/), [osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3), [Pzqqt/AnyKernel3](https://github.com/Pzqqt/AnyKernel3), [sisong/HDiffPatch](https://github.com/sisong/HDiffPatch)
