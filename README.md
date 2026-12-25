# Kernel Builder for Poco F5 / Redmi Note 12 Turbo (`marble` / `marblein`)

> **Language:** **English** | [Bahasa Indonesia](README.id.md)

[![Validate Builder](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml)
[![Check Updates](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml)
[![Device: marble / marblein](https://img.shields.io/badge/Device-Poco%20F5%20%28marble%29-success)](#supported-roms--kernel-trees)
[![Linux: 5.10 & 6.6](https://img.shields.io/badge/Linux-5.10%20%26%206.6%20GKI-informational)](#supported-roms--kernel-trees)
[![Core: Private](https://img.shields.io/badge/Core-Private%20%28All%20Rights%20Reserved%29-lightgrey)](#private-core-architecture)

Automated GitHub Actions kernel builder, verifier, and OTA release system for **Poco F5 / Redmi Note 12 Turbo** (`marble` / `marblein`, SM8450 / SM7475).

### Highlights
- **10 ROM Kernel Trees + Stock AOSPA LKM**: Paranoid Android (`AOSPA` + standalone vermagic-matched `kernelsu.ko` / `nomount.ko` LKM with automatic `android12` KMI detection), Bianca Project (**AOSP Linux 6.6**), Evolution X (**Linux 6.6**), PixelOS (**Linux 6.6**), LineageOS, crDroid, InfinityX, Lunaris, `Bouquet` (AOSP), and `Melt` (HyperOS).
- **Multi-Manager & Compact HDiffPatch Menu**: Official `KernelSU`, `KernelSU-Next`, `SukiSU-Nova`, `BakaSU`, and `BreKSU` shipped as single ZIPs or a compact multi-manager AnyKernel3 Vol+/Vol- menu ZIP (`KOWX712` also supported for AOSPA LKM).
- **Patch & Kconfig Ecosystem**: **SUSFS** (`stable` with auto-pinned official KernelSU, or `latest`), **NoMount**, **Droidspaces** (kABI-safe container patches), optional backports (`ntsync` via `patches/optional/`), and 28 Kconfig presets including 1-word bundles (`daily`, `gaming`, `winlator`, `container`, `otg_pro`).
- **Safety Gates, Backup & Provenance**: Pre-publish Quality Gate (boot budget, `.config` verification, KMI symvers guard, and historical size/module anomaly check), automatic first-install flashable stock backup (`/sdcard/<device>-kernel-backup/restore-kernel-*.zip`), cross-major-version (`5.10` / `6.6`) confirmation prompt, SLSA Build Provenance attestations, and SHA-256 verification.
- **Distribution Ready**: Web **KerneLab** PWA (`docs/index.html` + `manifest.webmanifest` + network-first `sw.js`, with `uname -r` Install Wizard, side-by-side Release Compare, Build Stats, **Tools & APKs** directory tab featuring KerneLab Android & root managers, QR codes, and CLI Composer), companion **KerneLab Native Android App** ([`tekocheng/kernelab-releases`](https://github.com/tekocheng/kernelab-releases) — Kotlin + Jetpack Compose + 16 KB Rust JNI/CLI engine with Root/Shizuku/Basic modes, slot-aware A/B partition flasher & backup incl. `vbmeta_system`, Live Charging Analyzer, Gaming Engines `fas-rs`/`AsoulOpt`, Hardware Tuner + 15s Bootloop Guard, Floating HUD, and optional Admin Actions console), In-App OTA `ota.json`, and Telegram Bot / Channel Manager integration.

---

## Supported ROMs & Kernel Trees

| Key / Variant | Source / Branch | Target ROM | Default Toolchain | Notes |
| --- | --- | --- | --- | --- |
| `aospa-shadedark` | `aospa-shadedark/kernel_manifest` (`calcite-xiaomi-sm8450`) | Paranoid Android (Calcite) | `android-r596125` | Auto-matches upstream `-android12-calcite` KMI `uname` format. |
| `aospa-lkm` | Stock AOSPA LKM (`calcite` / `beryl` / `vauxite`) | Stock AOSPA Kernel | Branch-matched (`r596125` / `r510928`) | Builds `kernelsu.ko` (5 variants / `All`) + repacked NoMount metamodule ZIP. See [`docs/aospa-lkm/README.md`](docs/aospa-lkm/README.md). |
| `evolutionx` | `Evolution-X-Devices/kernel_xiaomi_sm8450` (`cnb-6.6`) | Evolution X (Linux 6.6) | `android-r510928` | `gki-android15-6.6` SUSFS + auto KCFI Full LTO fixup. |
| `pixelos` | `tgiraud2007/android_kernel_xiaomi_sm8450-6.6` (`seventeen`) | PixelOS (Linux 6.6) | `android-r510928` | `gki-android15-6.6` SUSFS + 6.6 modules & devicetrees. |
| `bianca` | `nekoshirro/platform_kernel_xiaomi_marble` (`17-6.6`) | Bianca Project (AOSP 6.6) | `alchemist-24` | `gki-android15-6.6` SUSFS + `vendor/extra.config` + 6.6 modules & devicetrees. |
| `lineage` | `LineageOS/android_kernel_xiaomi_sm8450` (`lineage-24.0`) | Official LineageOS | `android-r596125` | Includes `lineage-24.0` modules & devicetrees. |
| `crdroid` | `crdroidandroid/android_kernel_xiaomi_sm8450` (`17.0`) | crDroid AOSP (Linux 5.10) | `android-r596125` | Supports `source_ref=16.0-marble` for crDroid 12.x. |
| `infinityx` | `aosp-pablo/android_kernel_xiaomi_sm8450` (`17`) | InfinityX / AOSP | `android-r596125` | Includes `17` modules & devicetrees. |
| `lunaris` | `dhanush281/android_kernel_xiaomi_sm8450` (`16.2`) | Lunaris AOSP | `android-r596125` | Backported 5.10.276 with automatic SUSFS compat adaptation. |
| `bouquet` | `Pzqqt/android_kernel_xiaomi_marble` (`bouquet_ci`) | AOSP (`Pzqqt/AnyKernel3`) | `llvm-slim-23.1.8` | Stock + KernelSU + SUSFS menu with Droidspaces upstream. |
| `melt` | `Pzqqt/android_kernel_xiaomi_marble` (`melt-rebase-4LazyGoogle`) | HyperOS (`Pzqqt/AnyKernel3`) | `llvm-slim-23.1.8` | HyperOS-only (`melt-seed` flasher archive). |

> **Flash rule:** Flash AOSP/LOS kernels (including `bouquet`) only on AOSP/LOS ROMs, and `melt` only on HyperOS. Check your current kernel string via `uname -r` in the **Web Kernel Hub** Install Wizard or Telegram `/compat <uname -r>` before flashing.

---

## Flashing, Auto-Backup, Hub & OTA

- **AnyKernel3 ZIP (Recommended daily install)**: Flash in recovery or a kernel flasher app. Preserves your ROM's original boot header metadata.
- **Automatic First-Install Stock Backup**: On first flash over a non-builder kernel, AnyKernel3 backs up your original kernel to a self-contained flashable restore ZIP in `/sdcard/<device>-kernel-backup/restore-kernel-<device><slot>-<timestamp>.zip`.
- **Kernel Version, KSU LKM & KMI Guards**: Flashing across Linux major series (`5.10` ↔ `6.6`) requires explicit **Vol+** confirmation. Kernel builds automatically apply the Bouquet/Melt-style `CONFIG_MODVERSIONS` symbol-CRC bypass for `kernelsu` and `nomount` LKMs (`kernel/module.c` on Linux 5.10, `kernel/module/version.c` on Linux 6.6). Before flashing, AnyKernel3 inspects `ramdisk.cpio` (including compressed ramdisks) for existing **KernelSU LKM** (`kernelsu.ko`): compatible LKM (exact `vermagic`, same Android GKI generation such as `android12-5.10` / `android15-6.6`, or standard `clang 12.0.5` `android12-5.10` LKM like KowSU/official KernelSU) is preserved and skips built-in KSU/SUSFS menu prompts so only the Stock kernel is replaced, while incompatible LKM or LKM conflicting with a single-variant built-in GKI KSU ZIP is safely uninstalled (restoring `init.real` when present) and Magisk + KSU combinations trigger a clear warning. Optional post-boot KMI-safe tweaks (`post_boot_tweaks=true`: MGLRU, TCP BBR, ZRAM tuning) and `/dev/ntsync` udev/perm script (`CONFIG_NTSYNC=y`) are handled automatically.
- **Opt-In Fastboot `boot.img`**: Set `build_boot_img=true` to also attach a GKI v4 header-only `boot.img` + `.sha256` alongside the AK3 ZIP.
- **Root Managers, SUSFS, NoMount & Extra Kconfig Bundles**:
  - `kernelsu` (`tiann/KernelSU`), `kernelsu-next` (`pershoot/KernelSU-Next`), `sukisu-nova` (`SukiSU-Nova/SukiSU-Nova`), `bakasu` (`Baka-SU/BakaSU`), `breksu` (`rrr333nnn333/BreKSU`)
  - 1-word Kconfig bundles: `daily` (`bbr + f2fs_compress + zstd + mglru`), `gaming` (`bbr + ntsync + gamepads + lz4 + uinput_uhid`), `winlator` (`ntsync + gamepads + uinput_uhid + lz4 + tmpfs_xattr`), `container` (`docker_lxc + overlayfs + tmpfs_xattr + bpf_jit + zram_writeback`), `otg_pro` (`ntfs3 + exfat + usb_serial + usb_eth + hid_gadget`), plus raw `CONFIG_*` overrides.
- **In-App OTA (`ota.json`) & Web KerneLab**: Every release publishes `ota.json` (compatible with Franco Kernel Manager, SmartPack, and Horizon Kernel Flasher) and feeds the static GitHub Pages **KerneLab** (`docs/index.html`, with `Verified` tested badges alongside KMI & feature filters).
- **On-Device Health & Verification (`kb-check.sh`)**: Installed automatically under `/sdcard/<device>-kernel-backup/kb-check.sh` (supports `--brief` for Telegram `/verify` and `--doctor` safe permission cleanup).

---

## GitHub Actions Workflows

| Category | Workflow | File | Purpose |
| --- | --- | --- | --- |
| Build | **Build Kernel AOSPA** | `build-aospa.yml` | Dedicated Paranoid Android builder (`image-only`, `full`, `image-menu`, `uname_hash`). |
| Build | **Build AOSPA LKM** | `build-aospa-lkm.yml` | Vermagic-matched `kernelsu.ko` & NoMount metamodule ZIP for stock AOSPA. |
| Build | **Build Kernel AOSP** | `build-aosp.yml` | Multi-ROM AOSP / LineageOS builder (5.10 & 6.6). |
| Build | **Build Kernel Custom** | `build-custom.yml` | External Git repo or manifest (`owner/repo#branch`). |
| Build | **Build Kernel Bouquet / Melt** | `build-pzqqt.yml` | Pzqqt AOSP (`bouquet`) & HyperOS (`melt`) menu builder. |
| Automation | **Smart Auto-Build** | `auto-build.yml` | Zero-clone `git ls-remote` + upstream risk detector; builds only when upstream changes. |
| Automation | **Auto-Retry Watcher** | `auto-retry.yml` | Auto-recovers crashed/OOM hosted runners once per run. |
| Guard / Preflight | **Pre-Flight Conflict Guard** | `preflight.yml` | ~60 s zero-compile patch, SUSFS & Kconfig conflict check. |
| Guard / Preflight | **Fast Dry-Run** | `dry-run.yml` | Parallel `olddefconfig` & patch matrix across 1 or all sources. |
| Guard / Preflight | **Compatibility Matrix** | `compat-matrix.yml` | Scheduled/manual compatibility matrix check across sources/managers. |
| Guard / Preflight | **Test SUSFS Sandbox** | `test-susfs.yml` | Validates SUSFS + manager patch combinations on demand. |
| Monitoring | **Check SUSFS Stable Updates** | `check-updates.yml` | Daily SUSFS/NoMount Auto-PRs, upstream risk monitor, manager health, `CORE_REPO_TOKEN` expiry watchdog & AOSPA LKM triple tracker. |
| Monitoring | **Weekly Upstream Digest** | `weekly-digest.yml` | Opt-in Sunday channel summary of releases & upstream activity. |
| Telegram / News | **Telegram Bot & News Feed** | [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact) | Standalone public companion repo hosting the Cloudflare Worker Admin Bot (`bot/worker.js`, `deploy-bot.yml`) and Automated Telegram News Feed (`news-feed.yml`, `config/news-feeds.json`). |
| Telegram / Ops | **Promote Release** | `promote-release.yml` | Promotes tested draft/beta release to stable & uploads verified ZIP publicly. |
| Telegram / Ops | **Telegram Channel Manager** | `channel-manager.yml` | Manages live pinned release index message, slot removal, in-place caption edits & emergency `/yank` release pull ([Ops Guide](docs/operations/README.md)). |
| Telegram / Ops | **Reproduce Build** | `reproduce.yml` | Re-runs exact historical build (`reproduce.json` or `plan.env` recovery) with optional overrides. |
| Maintenance | **Add Device / Source / Manager / Toolchain** | `add-device.yml`, `add-source.yml`, `add-manager.yml`, `update-toolchain.yml` | Validated 1-click Auto-PR onboarding workflows. |
| Maintenance | **Clean Releases / Cleanup / State Backup** | `clean-releases.yml`, `cleanup.yml`, `state-backup.yml` | Release pruning (protects `melt-seed` & `latest`), daily run/ccache hygiene, and weekly SHA-256 backup/restore for internal draft states ([Ops Guide](docs/operations/README.md)). |
| CI | **Validate Builder** | `validate.yml` | Runs schema validation, unit tests, `shellcheck`, and `actionlint`. |

---

<details id="private-core-architecture">
<summary><strong>Owner Configuration, Secrets/Variables & Private Core Architecture</strong></summary>

### Private Core Architecture (`tekocheng/kernel-builder-core`)
Build orchestration scripts and automation logic live in the private repository **`tekocheng/kernel-builder-core`** (`/scripts/` is `.gitignore`d in this public repository). Every workflow job invokes `.github/actions/fetch-core` to enforce upstream repository identity (`tekocheng/kernel-builder`) and hydrate `./scripts/` using `secrets.CORE_REPO_TOKEN`. External forks or untrusted PRs are blocked before running any core script. Verified toolchain archives and `HDiffPatch v4.12.2` (`432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a`) are SHA-256 checked per `config/runner.json`.

In this public repository, the Web Kernel Hub uses a modular layout ([`docs/app.js`](docs/app.js) + `docs/js/*.js`), while the Telegram Control Bot and News Feed live in [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact).

### Required & Optional Secrets
- `CORE_REPO_TOKEN` *(Required)* — Fine-grained PAT (`Contents: Read-only` on `tekocheng/kernel-builder-core`).
- `WORKFLOW_PR_TOKEN` *(Optional)* — PAT with `Contents: write`, `Pull requests: write`, and `Workflows: write` on `tekocheng/kernel-builder` (needed only when Auto-PR workflows `add-device.yml`, `add-manager.yml`, `add-source.yml`, or `update-toolchain.yml` push `.github/workflows/*.yml` edits; falls back to `GITHUB_TOKEN`).
- `TELEGRAM_BOT_TOKEN` — Telegram Bot API token for build/ops notifications & Cloudflare Bot replies.
- `TELEGRAM_CHAT_ID` — Public release channel/chat (comma-separated, optional `:<topic_id>`).
- `TELEGRAM_ADMIN_CHAT_ID` *(Secret or Variable)* — Private admin chat for start/failure/recovery alerts, pre-flight, auto-retry, and draft previews.
- `TELEGRAM_TOPIC_ID` *(Secret or Variable)* — Default forum `message_thread_id`.

### Optional Repository Variables
- **Core / Identity**: `CORE_REPO`, `CORE_REF`, `KBUILD_BUILD_USER`, `KBUILD_BUILD_HOST`, `KERNEL_HUB_URL`.
- **Smart Auto-Build & LKM**: `AUTOBUILD_ENABLED`, `AUTOBUILD_SOURCES`, `AUTOBUILD_SOURCE`, `AUTOBUILD_MANAGER`, `AUTOBUILD_SUSFS`, `AUTOBUILD_NOMOUNT`, `AUTOBUILD_DROIDSPACES`, `AUTOBUILD_EXTRA_KCONFIG`, `AUTOBUILD_LTO`, `AUTOBUILD_UNAME_HASH`, `AUTOBUILD_BOOT_IMG`, `AUTOBUILD_POST_BOOT_TWEAKS`, `AUTOBUILD_PUBLISH`, `AUTOBUILD_PREFLIGHT_GUARD`, `AUTOBUILD_LKM_ENABLED` (`true` auto-dispatches `build-aospa-lkm.yml` as draft when `check-updates.yml` detects a new AOSPA triple).
- **Telegram & Channel Manager**: `TELEGRAM_NOTIFY_START`, `TELEGRAM_ADMIN_NOTIFY_SUCCESS`, `TELEGRAM_AUTO_PIN`, `TELEGRAM_PIN_MODE` (`index`/`latest`/`off`), `TELEGRAM_INDEX_TITLE`, `TELEGRAM_UNPIN_PREVIOUS`, `TELEGRAM_HASHTAGS`, `TELEGRAM_TOPIC_MAP`, `TELEGRAM_INLINE_BUTTONS` (public release posts show `Releases`/`OTA`/`Hub` buttons with zero emojis while `Run Logs`, `Promote to Public`, and CI ops alerts stay Admin DM only), `TELEGRAM_SEND_ZIP`, `TELEGRAM_PROMOTE_ONLY`, `WEEKLY_DIGEST_ENABLED`. *(News feed variables `NEWS_FEED_ENABLED`, `TELEGRAM_NEWS_CHAT_ID`, `TELEGRAM_NEWS_TOPIC_ID` live in [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact).)*
- **Auto-Retry**: `AUTO_RETRY_ENABLED`, `AUTO_RETRY_FALLBACK_THIN`.

</details>

---

## Credits

Full credit goes to the original upstream developers and maintainers:

- **Kernel trees**: [aospa-shadedark](https://github.com/aospa-shadedark) ([pa-gr](https://github.com/pa-gr)), [nekoshirro](https://github.com/nekoshirro), [LineageOS](https://github.com/LineageOS), [crdroidandroid](https://github.com/crdroidandroid), [aosp-pablo](https://github.com/aosp-pablo), [dhanush281](https://github.com/dhanush281), [Evolution-X-Devices](https://github.com/Evolution-X-Devices), [tgiraud2007](https://github.com/tgiraud2007), [Pzqqt](https://github.com/Pzqqt)
- **Root managers & patches**: [tiann/KernelSU](https://github.com/tiann/KernelSU), [pershoot/KernelSU-Next](https://github.com/pershoot/KernelSU-Next), [SukiSU-Nova](https://github.com/SukiSU-Nova/SukiSU-Nova), [Baka-SU](https://github.com/Baka-SU/BakaSU), [rrr333nnn333/BreKSU](https://github.com/rrr333nnn333/BreKSU), [KOWX712/KernelSU](https://github.com/KOWX712/KernelSU), [simonpunk/susfs4ksu](https://gitlab.com/simonpunk/susfs4ksu), [maxsteeel/nomount](https://github.com/maxsteeel/nomount), [ravindu644/Droidspaces-OSS](https://github.com/ravindu644/Droidspaces-OSS)
- **Toolchains & packaging**: [Google Android Clang prebuilts](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86), [Alchemist-LLVM](https://github.com/nekoshirro/Alchemist-LLVM), [LLVM Project](https://github.com/llvm/llvm-project), [kernel.org LLVM slim](https://cdn.kernel.org/pub/tools/llvm/files/), [osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3), [Pzqqt/AnyKernel3](https://github.com/Pzqqt/AnyKernel3), [sisong/HDiffPatch](https://github.com/sisong/HDiffPatch)
