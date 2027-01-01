# Kernel Builder (`marble` / `marblein`)

[![Validate Builder](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml)
[![Check Updates](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml)
[![Device: marble / marblein](https://img.shields.io/badge/Device-Poco%20F5%20%28marble%29-success)](#supported-roms)
[![Linux: 5.10 & 6.6](https://img.shields.io/badge/Linux-5.10%20%26%206.6%20GKI-informational)](#supported-roms)
[![Core: Private](https://img.shields.io/badge/Core-Private-lightgrey)](#private-core--configuration)

GitHub Actions workflows that build, check, and publish Android kernels and OTA metadata for Poco F5 / Redmi Note 12 Turbo (`marble` / `marblein`, SM8450 / SM7475).

The Web Hub (Bootkit PWA) at [`docs/index.html`](docs/index.html) includes the `uname -r` Install Wizard, Release Compare, Build Stats, Tools & APKs, and CLI Composer. Companion Android releases live in [`tekocheng/bootkit`](https://github.com/tekocheng/bootkit) (A/B flasher, backup, and GitHub Actions runner), alongside [`tekocheng/nagi`](https://github.com/tekocheng/nagi) and [`tekocheng/hone`](https://github.com/tekocheng/hone). The Telegram bot and news feed live in [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact).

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

## Flashing and features

Flash each AnyKernel3 ZIP in recovery or a kernel flasher app. When you flash over a different kernel for the first time, the installer saves a restore ZIP at `/sdcard/<device>-kernel-backup/restore-kernel-*.zip` and copies `kb-check.sh` (`--brief`, `--doctor`) there. Every release also publishes `ota.json`.

Before publishing, workflows run a Quality Gate (boot image size, `.config`, KMI symvers, and anomaly checks), write SHA-256 checksums, and attach SLSA provenance. If you flash across `5.10` and `6.6`, AnyKernel3 prompts for Vol+ confirmation. On Stock builds it keeps compatible KernelSU LKMs and removes conflicting ones.

Pass one or more comma-separated values to the `managers` input (`kernelsu`, `kernelsu-next`, `sukisu-nova`, `bakasu`, `breksu`) to build either a single ZIP or an HDiffPatch Vol+/Vol- menu ZIP. AOSPA LKM also supports `KOWX712` ([docs](docs/aospa-lkm/README.md)). Builds can include SUSFS (`stable` pinned or `latest`), NoMount, Droidspaces, optional backports ([`patches/`](patches/README.md)), and 28 Kconfig presets including 5 bundles (`daily`, `gaming`, `winlator`, `container`, `otg_pro`).

## Workflows

| Group | Files | Purpose |
| --- | --- | --- |
| Build | `build-aospa.yml`, `build-aospa-lkm.yml`, `build-aosp.yml`, `build-custom.yml`, `build-pzqqt.yml` | Build AOSPA, AOSPA LKM, AOSP/LOS, custom repo/manifest, and Bouquet/Melt kernels |
| Automation | `auto-build.yml`, `auto-retry.yml` | Run upstream change builds ([docs](docs/auto-build/README.md)) and retry OOM or crash failures once |
| Checks | `preflight.yml`, `dry-run.yml`, `compat-matrix.yml`, `test-susfs.yml`, `validate.yml` | Check patches and Kconfig, run dry-run matrix, test SUSFS in a sandbox, and lint configs |
| Monitoring | `check-updates.yml`, `weekly-digest.yml` | Check SUSFS and NoMount twice daily (`05:23` and `17:23 UTC`), track AOSPA LKM and token expiry daily (`05:23 UTC`), and post Sunday digests |
| Release and ops | `promote-release.yml`, `channel-manager.yml`, `reproduce.yml` | Promote drafts, manage Telegram index and yanks ([docs](docs/operations/README.md)), and rerun builds |
| Maintenance | `add-device.yml`, `add-source.yml`, `add-manager.yml`, `update-toolchain.yml`, `clean-releases.yml`, `cleanup.yml`, `state-backup.yml` | Open onboarding PRs, prune releases (keeping `melt-seed`, `latest`, state releases, and drafts), clean caches, and back up state |

## Private Core & Configuration

<details id="private-core-architecture">
<summary><strong>Private core, secrets, and repository variables</strong></summary>

Build scripts live in the private repository `tekocheng/kernel-builder-core` (`/scripts/` is ignored here). `.github/actions/fetch-core` verifies that the workflow runs in `tekocheng/kernel-builder` and pulls those scripts with `CORE_REPO_TOKEN`. Builds verify `HDiffPatch v4.12.2` against the SHA-256 pin in `config/runner.json` (`432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a`).

### Secrets

| Secret | Required | Purpose |
| --- | --- | --- |
| `CORE_REPO_TOKEN` | Yes | Fine-grained PAT (`Contents: Read-only`) on `tekocheng/kernel-builder-core` |
| `WORKFLOW_PR_TOKEN` | No | PAT (`Contents`, `Pull requests`, `Workflows`: write) for Auto-PR workflow edits |
| `TELEGRAM_BOT_TOKEN` | No | Bot token for release posts and admin alerts |
| `TELEGRAM_CHAT_ID` | No | Target channel or chat ID for public release posts |
| `TELEGRAM_ADMIN_CHAT_ID` | No | Private chat ID for admin alerts (can also be set as a variable) |
| `TELEGRAM_TOPIC_ID` | No | Default forum thread ID (can also be set as a variable) |

### Variables

Core: `CORE_REPO`, `CORE_REF`, `KBUILD_BUILD_USER`, `KBUILD_BUILD_HOST`, `KERNEL_HUB_URL`.

Auto-build and LKM: `AUTOBUILD_ENABLED`, `AUTOBUILD_SOURCES`, `AUTOBUILD_SOURCE`, `AUTOBUILD_MANAGER`, `AUTOBUILD_SUSFS`, `AUTOBUILD_NOMOUNT`, `AUTOBUILD_DROIDSPACES`, `AUTOBUILD_EXTRA_KCONFIG`, `AUTOBUILD_LTO`, `AUTOBUILD_UNAME_HASH`, `AUTOBUILD_POST_BOOT_TWEAKS`, `AUTOBUILD_PUBLISH`, `AUTOBUILD_PREFLIGHT_GUARD`, `AUTOBUILD_LKM_ENABLED`.

Telegram and retry: `TELEGRAM_NOTIFY_START`, `TELEGRAM_ADMIN_NOTIFY_SUCCESS`, `TELEGRAM_AUTO_PIN`, `TELEGRAM_PIN_MODE`, `TELEGRAM_INDEX_TITLE`, `TELEGRAM_UNPIN_PREVIOUS`, `TELEGRAM_HASHTAGS`, `TELEGRAM_TOPIC_MAP`, `TELEGRAM_INLINE_BUTTONS`, `TELEGRAM_SEND_ZIP`, `TELEGRAM_PROMOTE_ONLY`, `WEEKLY_DIGEST_ENABLED`, `AUTO_RETRY_ENABLED`, `AUTO_RETRY_FALLBACK_THIN`.

News feed variables live in [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact).

</details>

## Credits

| Area | Projects |
| --- | --- |
| Kernel trees | [aospa-shadedark](https://github.com/aospa-shadedark) ([pa-gr](https://github.com/pa-gr)), [nekoshirro](https://github.com/nekoshirro), [LineageOS](https://github.com/LineageOS), [crdroidandroid](https://github.com/crdroidandroid), [aosp-pablo](https://github.com/aosp-pablo), [dhanush281](https://github.com/dhanush281), [Evolution-X-Devices](https://github.com/Evolution-X-Devices), [tgiraud2007](https://github.com/tgiraud2007), [Pzqqt](https://github.com/Pzqqt) |
| Root and patches | [tiann/KernelSU](https://github.com/tiann/KernelSU), [pershoot/KernelSU-Next](https://github.com/pershoot/KernelSU-Next), [SukiSU-Nova](https://github.com/SukiSU-Nova/SukiSU-Nova), [Baka-SU](https://github.com/Baka-SU/BakaSU), [rrr333nnn333/BreKSU](https://github.com/rrr333nnn333/BreKSU), [KOWX712/KernelSU](https://github.com/KOWX712/KernelSU), [simonpunk/susfs4ksu](https://gitlab.com/simonpunk/susfs4ksu), [maxsteeel/nomount](https://github.com/maxsteeel/nomount), [ravindu644/Droidspaces-OSS](https://github.com/ravindu644/Droidspaces-OSS) |
| Toolchains and packaging | [Android Clang](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86), [Alchemist-LLVM](https://github.com/nekoshirro/Alchemist-LLVM), [LLVM](https://github.com/llvm/llvm-project), [kernel.org LLVM slim](https://cdn.kernel.org/pub/tools/llvm/files/), [osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3), [Pzqqt/AnyKernel3](https://github.com/Pzqqt/AnyKernel3), [sisong/HDiffPatch](https://github.com/sisong/HDiffPatch) |
