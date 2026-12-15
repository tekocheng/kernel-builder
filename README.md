# Kernel Builder for Poco F5 / Redmi Note 12 Turbo (`marble` / `marblein`)

> **Language:** **English** | [Bahasa Indonesia](README.id.md)

[![Validate Builder](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml)
[![Check Updates](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/check-updates.yml)
[![Device: marble / marblein](https://img.shields.io/badge/Device-Poco%20F5%20%28marble%29-success)](#included-kernel-sources)
[![Linux: 5.10 & 6.6](https://img.shields.io/badge/Linux-5.10%20%26%206.6%20GKI-informational)](#included-kernel-sources)
[![License: WTFPL](https://img.shields.io/badge/License-WTFPL-blue.svg)](LICENSE)

All-in-one GitHub Actions kernel builder for **Poco F5 / Redmi Note 12 Turbo** (`marble` / `marblein`, SM8450 / SM7475) — easily extensible to other Android devices via `config/devices/*.env`.

### Highlights
- **9 Ready-to-Build ROM Trees**: Paranoid Android (`AOSPA`), Evolution X (**Linux 6.6**), PixelOS (**Linux 6.6**), LineageOS, crDroid, InfinityX, Lunaris, `Bouquet` (AOSP), and `Melt` (HyperOS) — plus **Build Kernel Custom** for any Git repo or repo manifest.
- **4 Root Managers + Multi-Manager Volume-Key Menu**: `KernelSU` (official), `KernelSU-Next`, `SukiSU-Nova`, and `BakaSU` — build single ZIPs or pack Stock + multiple managers + SUSFS into one compact **HDiffPatch** interactive menu ZIP.
- **Built-In Patch Ecosystem & Pre-Flight Guard**: **SUSFS** (`stable` with auto-pinned official KernelSU, or `latest`), **NoMount**, **Droidspaces** (kABI-safe container patches), **28 Kconfig presets & 1-word bundles** (`daily`, `gaming`, `winlator`, `container`, `otg_pro`, `bbr`, `ntsync`, `mglru`, `ntfs3`, `gamepads`, `uinput_uhid`, `usb_eth`, `hid_gadget`, `docker_lxc`, `cifs_smb`, `usb_serial`, ...), config-driven `patches/optional/` (`config/optional-patches.json`), local `patches/`, and a ~60 s zero-compile **Pre-Flight Conflict Guard** (`preflight.yml`, also automatic in `auto-build.yml`) that checks Kconfig, patches, and SUSFS before compiling.
- **End-User Distribution Ready**: Automatic **In-App OTA `ota.json`** (Franco Kernel Manager / SmartPack / Horizon Kernel Flasher), **Web Kernel Hub** (`docs/index.html` with **Install Wizard** `uname -r` auto-matcher, **Side-by-Side Release Compare**, **Build Stats SVG charts**, **Interactive Build Composer**, feature badges, shareable filter links, & QR codes for 1-click GitHub Pages), **SLSA Build Provenance Attestations** (`actions/attest@v4`), **opt-in GKI v4 fastboot `boot.img`**, **KMI & ZIP Size Auto-Diff + Inter-Release Changelog**, SHA-256 checksums, Telegram delivery (inline buttons, per-source topic routing, admin-only ops alerts), and optional **Smart Auto-Build**.
- **Multi-Device Onboarding & Private Core Protection**: One-click Auto-PR workflows for **Multi-Device Templates** (`add-device.yml` with SM8450/SM8550/SM8650/GKI 6.6 profiles), **Kernel Sources** (`add-source.yml`), **Root Managers** (`add-manager.yml`), and **Toolchains** (`update-toolchain.yml`), backed by a **Private Core Repo & Anti-Fork Guard** (`.github/actions/fetch-core`) that keeps `scripts/` in a private repository (`tekocheng/kernel-builder-core`) and hydrates them at CI runtime.
- **Fast & Hardened CI**: 4 GB toolchain-split `ccache` + active ThinLTO cache/thread wrapper, **Auto-Retry Watcher** (`auto-retry.yml` on runner communication loss), **Per-Source Release Cleanup** (`clean-releases.yml`), **Fast Dry-Run Compatibility Matrix (`all` mode)**, **One-Click Reproduce** (`reproduce.yml`), parallel `rmz` runner disk cleaner, up to 24 GB swapfile (+ zram) & OOM runner protection, automatic Full LTO + KCFI 6.6 fixup, and 550+ automated unit/schema/lint checks.

---

## Quick Setup

Configure required and optional features in **Settings → Secrets and variables → Actions** without editing code:

1. *(Required — Private Core Repo)* Under **Secrets**, add `CORE_REPO_TOKEN` — a Fine-grained PAT with **Contents: Read-only** access to your private core repository (`tekocheng/kernel-builder-core`). Optionally set **Variables** `CORE_REPO` (`owner/repo`) and `CORE_REF` (default `main`) if you use a custom core repository or branch.
2. *(Optional — Custom Build Identity)* Under **Variables**, add:
   - `KBUILD_BUILD_USER` — your username in `/proc/version` (e.g. `myname`, overrides `marble.env` and source defaults).
   - `KBUILD_BUILD_HOST` — your build host name (e.g. `build-host`).
3. *(Optional — Telegram Delivery)* Under **Secrets**, add `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (public release channel/chat; supports comma-separated targets and `chat_id:topic_id`), and `TELEGRAM_ADMIN_CHAT_ID` (private admin chat for ops alerts, pre-flight warnings, auto-retry notices, and build-start/failure DMs).
4. *(Optional — Smart Auto-Build)* Under **Variables**, set `AUTOBUILD_ENABLED=true` (and optionally `AUTOBUILD_SOURCES=aospa-shadedark,evolutionx,lineage`, `AUTOBUILD_MANAGER`, `AUTOBUILD_SUSFS`, `AUTOBUILD_NOMOUNT`, `AUTOBUILD_DROIDSPACES`, `AUTOBUILD_EXTRA_KCONFIG`, `AUTOBUILD_LTO`, `AUTOBUILD_UNAME_HASH`, `AUTOBUILD_BOOT_IMG`, `AUTOBUILD_POST_BOOT_TWEAKS`, `AUTOBUILD_PREFLIGHT_GUARD`, `AUTOBUILD_PUBLISH`).
5. *(Optional — Web Kernel Hub)* Enable **Settings → Pages → Source: Deploy from a branch (`main` / `/docs`)** to publish a zero-maintenance release & OTA portal with **Latest per ROM**, **Install Wizard (`uname -r` matcher)**, **Release Compare**, **Interactive Build Composer**, **Build Stats**, **feature badges**, **shareable filter links**, **QR codes**, and **Trees & Presets** (optionally set `vars.KERNEL_HUB_URL` for a Telegram `[Hub]` button).
6. *(Required for HyperOS Melt)* Upload a `Melt*.zip` / `Glow*.zip` flasher seed to a published Release tagged `melt-seed` in your repository (`build-pzqqt.yml` pulls it automatically).
7. Open **Actions**, choose a workflow below, and click **Run workflow**.

---

## Which Workflow Should I Pick?

| Goal | Workflow | File | Highlights |
| --- | --- | --- | --- |
| Paranoid Android (`aospa-shadedark`) | **Build Kernel AOSPA** | `build-aospa.yml` | Dedicated standalone workflow for AOSPA with official AOSPA `uname` formatting (`uname_hash` toggle), multi-manager `image-menu`, `full` techpack modules, and `boot.img`. |
| Stock AOSPA LKM (`kernelsu.ko` & `nomount.ko`) | **Build AOSPA LKM** | `build-aospa-lkm.yml` | Compiles vermagic-matched KernelSU LKM (5 variants or `All`) and/or repacked flashable NoMount metamodule ZIP for stock AOSPA kernels (`uname -r` triple pin supported). See [`docs/aospa-lkm/README.md`](docs/aospa-lkm/README.md). |
| Evolution X 6.6, PixelOS 6.6, LineageOS, crDroid, InfinityX, Lunaris | **Build Kernel AOSP** | `build-aosp.yml` | Dedicated AOSP/LineageOS workflow with multi-manager `image-menu`, `full` techpack modules, toolchains, LTO, `uname_run_id`, and `boot.img`. |
| Any external Git kernel or repo manifest | **Build Kernel Custom** | `build-custom.yml` | Point at `owner/repo#branch` with the full patch, Kconfig, menu, and OTA pipeline. |
| Pzqqt `Bouquet` (AOSP) or `Melt` (HyperOS) | **Build Kernel Bouquet / Melt** | `build-pzqqt.yml` | Unified Pzqqt builder with Stock + KernelSU + SUSFS menu, `melt-seed` auto-discovery, selectable toolchains, and `uname_hash` toggle. |
| Hands-free daily updates only when upstream changes | **Smart Auto-Build** | `auto-build.yml` | Zero-clone `git ls-remote` fingerprint check; skips in ~15 s when unchanged, builds + publishes `ota.json` when updated. See [`docs/auto-build/README.md`](docs/auto-build/README.md). |
| Fast patch & defconfig check (single or `all` parallel matrix) | **Fast Dry-Run (Patch & Config Check)** | `dry-run.yml` | Tests one source or all 7 sources in parallel (`kernel_source=all`), applies patches + `olddefconfig` + audit, outputs a PASS/FAIL compatibility matrix table + optional Telegram summary. |
| Zero-compile pre-flight patch, SUSFS & Kconfig guard (~60 s) | **Pre-Flight Conflict Guard** | `preflight.yml` | Sparse-checks kernel Kconfig, local/optional patches, and SUSFS compatibility without compiling; also runs automatically inside `auto-build.yml` and via Telegram `/preflight`. |
| Rebuild an older release or run with 1 click | **Reproduce Build** | `reproduce.yml` | Give a Release tag or Run ID (plus optional overrides) to automatically dispatch the exact matching workflow via `reproduce.json`. |
| Add a new Android device from SoC template | **Add Device (Auto-PR)** | `add-device.yml` | Generates `config/devices/<codename>.env` from `config/device-templates.json` (SM8450/SM8550/SM8650/GKI 6.6/single-defconfig), syncs workflows, Bot `DEVICES`, and Hub selects, validates, and opens a PR. |
| Probe & onboard a new ROM kernel source | **Add Kernel Source (Auto-PR)** | `add-source.yml` | Auto-detects Linux 5.10/6.6, defconfig mode, SUSFS branch, toolchain, and companion modules/DT repos; updates `config/sources.json`, workflows (including `preflight.yml`), and Bot; opens a PR. |
| Add a new root manager | **Add Root Manager (Auto-PR)** | `add-manager.yml` | Adds a manager to `config/managers.json`, wires workflow toggles & Bot flags, validates, and opens a PR. |
| Bump a toolchain with verified SHA-256 PR | **Update Toolchain (Auto-PR)** | `update-toolchain.yml` | Resolves latest upstream release, hashes archive SHA-256, runs `validate.py` + unit tests, and opens a ready-to-merge PR. |
| Upstream, manager & patch health monitoring *(daily)* | **Check SUSFS Stable Updates** | `check-updates.yml` | Tracks `susfs4ksu` pins (with Auto-PR), upstream toolchains, sources, all 4 root managers, and runs pre-flight checks on `patches/` + `patches/optional/`. |
| Weekly channel summary *(Sunday, opt-in)* | **Weekly Upstream Digest** | `weekly-digest.yml` | Posts weekly published releases, upstream ROM kernel commits, and root manager/SUSFS status to Telegram (enable schedule via `vars.WEEKLY_DIGEST_ENABLED=true`). |
| CI guardrails *(auto on push/PR)* | **Validate Builder** | `validate.yml` | Hydrates private core `scripts/`, runs `scripts/validate.py`, 550+ unit tests, `bash -n`, `shellcheck`, and SHA-256-verified `actionlint`. |
| Auto-recover runner OOM / disconnect *(auto)* | **Auto-Retry Watcher** | `auto-retry.yml` | Detects hosted runner communication-loss crashes and retries once automatically (admin-only Telegram alerts; disable via `vars.AUTO_RETRY_ENABLED=false`). |
| Clean old Releases keeping only latest & `melt-seed` | **Clean Releases (Keep Latest & Melt-Seed)** | `clean-releases.yml` | Deletes old GitHub Releases & Git tags while always protecting `melt-seed`, `latest`, and drafts; supports `per-source` (keep newest per ROM) or `global-latest` (keep only 1 global Latest) plus `dry_run` preview. |
| Storage & cache hygiene *(daily)* | **Cleanup** | `cleanup.yml` | Trims old finished workflow runs and prunes stale `ccache` entries while keeping toolchain caches intact. |

---

## How the Build Stages Work

Each workflow splits compilation into clear Actions steps so failures are immediately visible:

### `image-only` and `full` (AOSPA, AOSP, Custom, Smart Auto-Build)
1. **Prepare & Fetch**: generates `plan.env`, installs host packages, clones the kernel tree (shallow depth 10 for auto-changelog; parallel for repo manifests), and unpacks/verifies the toolchain.
2. **Patch NoMount** *(skipped when `nomount=none` or `builtin_nomount=true`)*: runs the NoMount setup script and verifies `CONFIG_NOMOUNT=y` stays enabled.
3. **Patch Droidspaces** *(skipped unless `droidspaces=true`)*: applies GKI kABI padding relocations (`scripts/apply_droidspaces.py`) and enables ABI-safe container options (`CONFIG_SYSVIPC`, `CONFIG_POSIX_MQUEUE`, `CONFIG_IPC_NS`, `CONFIG_PID_NS`, `CONFIG_DEVTMPFS`, `CONFIG_USER_NS`, NAT66/UFW/Fail2ban/tmpfs ACL). Bouquet and Melt already include Droidspaces upstream.
4. **Patch SUSFS** *(skipped when `susfs=none`)*: fetches `susfs4ksu`, runs `scripts/apply_susfs_compat.py` if upstream backports drift, and applies kernel + manager SUSFS patches.
5. **Build Kernel**: compiles `Image` (plus DTBs and 17 SM8450 techpack modules in `full` mode), packs AnyKernel3 ZIP (and optional GKI v4 `boot.img` when `build_boot_img=true`), writes `build-manifest.json` + `reproduce.json` + `kernel-audit.json` + `build-stats.json`, and posts the GitHub Step Summary table.

### `image-menu` (AOSPA, AOSP & Custom)
1. **Prepare & Fetch** → **Patch NoMount** → **Patch Droidspaces** → **Build Kernel (Stock)** (`CONFIG_KSU=n` baseline `Image`).
2. **Per-Manager Builds** *(only for checked managers)*: builds plain `<Manager>` and `<Manager> + SUSFS` variants sequentially and computes SHA-1-verified HDiffPatch binary diffs (`bs_patches/*.p`).
3. **Package Menu ZIP & Metadata**: bundles Stock `Image` + `bs_patches/*.p` + `anykernel-patch.sh` (Vol+ / Vol- selector in recovery or kernel flasher) into one compact ZIP.

### Pzqqt `Bouquet / Melt` (`build-pzqqt.yml`)
1. Resolves variant defaults, `susfs` channel (`latest`, `stable`, or `none`) from `config/patch.json`, selected `toolchain` (default `llvm-slim-23.1.7`), and HDiffPatch from `config/runner.json`.
2. Compiles Stock + modules, plain KernelSU (`ksu_ref`), and optional KernelSU + SUSFS (auto-pinning official `tiann/KernelSU` when `susfs=stable` and `ksu_ref=main`, re-applying `patches/` cleanly across variants, and verifying `CONFIG_KSU` / `CONFIG_KSU_SUSFS` post-`olddefconfig`).
3. Packages `Bouquet-Kernel-*.zip` (`Pzqqt/AnyKernel3@Marble-Bouquet`) or `Glow-Kernel-*.zip` (`Pzqqt/AnyKernel3@Marble-Melt`, seeded strictly from the `.zip` uploaded to your repository's `melt-seed` Release).

---

## Included Kernel Sources

### AOSP / LineageOS Presets (`config/sources.json`)

| Key | Repository / Branch | Fetch | Target ROM | Default Toolchain (`auto`) | Notes |
| --- | --- | --- | --- | --- | --- |
| `aospa-shadedark` | `aospa-shadedark/kernel_manifest` (`calcite-xiaomi-sm8450`) | `manifest` | Paranoid Android (Calcite) | `android-r596125` | Skips manifest prebuilt clang/gcc; uses selected toolchain. |
| `infinityx` | `aosp-pablo/android_kernel_xiaomi_sm8450` (`17`) | `git` | InfinityX / AOSP | `android-r596125` | Includes `17` modules & devicetrees. |
| `lineage` | `LineageOS/android_kernel_xiaomi_sm8450` (`lineage-24.0`) | `git` | Official LineageOS | `android-r596125` | Includes `lineage-24.0` modules & devicetrees. |
| `crdroid` | `crdroidandroid/android_kernel_xiaomi_sm8450` (`17.0`) | `git` | crDroid AOSP (Linux 5.10) | `android-r596125` | Modules/DTs on `16.0-marble`; `source_ref=16.0-marble` builds crDroid 12.x. |
| `lunaris` | `dhanush281/android_kernel_xiaomi_sm8450` (`5.10.276`) | `git` | Lunaris AOSP | `android-r596125` | Backported 5.10.276 (`apply_susfs_compat.py` handles SUSFS context). |
| `evolutionx` | `Evolution-X-Devices/kernel_xiaomi_sm8450` (`cnb-6.6`) | `git` | Evolution X (Linux 6.6) | `android-r510928` | `susfs_branch: gki-android15-6.6`; stock `kleaf@build-host` & `-android15-8-g<sha>-4k` uname; auto KCFI Full LTO fixup. |
| `pixelos` | `tgiraud2007/android_kernel_xiaomi_sm8450-6.6` (`seventeen`) | `git` | PixelOS (Linux 6.6) | `android-r510928` | `susfs_branch: gki-android15-6.6`; stock `kleaf@build-host` & `-android15-8-g<sha>-4k` uname; auto KCFI Full LTO fixup; includes `seventeen` 6.6 modules & DTs. |

### Pzqqt Sources (`build-pzqqt.yml`)

| Variant | Repository / Branch | Packaging | Target ROM | Toolchain |
| --- | --- | --- | --- | --- |
| `bouquet` | `Pzqqt/android_kernel_xiaomi_marble` (`bouquet_ci`) | `Pzqqt/AnyKernel3` (`Marble-Bouquet`, DTB + modules) | AOSP | `llvm-slim-23.1.7` |
| `melt` | `Pzqqt/android_kernel_xiaomi_marble` (`melt-rebase-4LazyGoogle`) | `Pzqqt/AnyKernel3` (`Marble-Melt`, modules + DTB) via `melt-seed` | HyperOS | `llvm-slim-23.1.7` |

> **Match your ROM:** Flash AOSP/LOS kernels (including `bouquet`) only on AOSP/LOS-based ROMs, and `melt` only on HyperOS.

---

## Compiler Toolchains (`config/toolchains.json`)

| Key | Source | Verification | `max_jobs` | Notes |
| --- | --- | --- | --- | --- |
| `android-r510928` | Google AOSP `android15-release` (`clang-r510928`, Clang 18.0.0) | Sparse Git checkout | `auto` | Official Android 15 GKI 6.6 compiler; default for `evolutionx` and `pixelos`. |
| `android-r596125` *(default)* | Google AOSP `main-kernel` (`clang-r596125`) | Sparse Git checkout | `auto` | Default for AOSPA, LineageOS, crDroid, InfinityX, and Lunaris. |
| `android-r614150` | Google AOSP `main-kernel` (`clang-r614150`, Clang 23.0.1) | Sparse Git checkout | `auto` | Newer AOSP Clang 23 toolchain; opt-in via dropdown. |
| `llvm-23.1.7` | GitHub `llvm/llvm-project` release (`23.1.7`) | Pinned SHA-256 | `2` | Capped make jobs to stay inside 16 GB runner RAM. |
| `llvm-slim-23.1.7` | `mirrors.edge.kernel.org` slim LLVM `23.1.7` | Pinned SHA-256 | `2` | Smaller kernel-focused archive; default for Bouquet & Melt. |

---

## Root Managers, Patches, Kconfig Presets & Output Formats

- **Managers (`config/managers.json`)**:
  - `kernelsu` (`tiann/KernelSU`, `main`) — Official KernelSU.
  - `kernelsu-next` (`pershoot/KernelSU-Next`, `dev-susfs`) — Built-in manager-side KSU_SUSFS.
  - `sukisu-nova` (`SukiSU-Nova/SukiSU-Nova`, `main`; switches to `builtin` when SUSFS is enabled).
  - `bakasu` (`Baka-SU/BakaSU`, `main`) — Built-in manager-side KSU_SUSFS.
- **SUSFS (`config/patch.json`)**: `none`, `latest` (branch tip of `gki-android12-5.10` or `gki-android15-6.6`), or `stable` (pinned commit per branch in `config/patch.json` with automatic official KernelSU commit pinning on SUSFS variants).
- **NoMount (`config/patch.json`)**: `none`, `dev`, or `stable` (`v2.3.1`). Automatically skipped for sources with `builtin_nomount: true`.
- **Droidspaces (`scripts/apply_droidspaces.py`)**: Opt-in GKI kABI-safe container patches (`droidspaces=true`).
- **Extra Kconfig (`config/kconfig-presets.json` & `scripts/apply_extra_kconfig.py`)**: 23 validated shorthand presets, **5 one-word meta-bundles**, plus raw `CONFIG_NAME=y|n|m|<int>|"<str>"` overrides applied before `olddefconfig` and verified post-`olddefconfig` (`--verify`):
  - **One-Word Bundles**: `daily` (`bbr + f2fs_compress + zstd + mglru`), `gaming` (`bbr + ntsync + gamepads + lz4 + uinput_uhid`), `winlator` (`ntsync + gamepads + uinput_uhid + lz4 + tmpfs_xattr`), `container` (`docker_lxc + overlayfs + tmpfs_xattr + bpf_jit + zram_writeback`), `otg_pro` (`ntfs3 + exfat + usb_serial + usb_eth + hid_gadget`)
  - **Network & VPN**: `bbr`, `westwood`, `wireguard`, `bpf_jit`, `ttl_hl`
  - **Filesystems, Memory & ZRAM**: `mglru`, `ntfs3`, `exfat`, `erofs`, `lz4`, `zstd`, `f2fs_compress`, `zram_writeback`, `tmpfs_xattr`, `overlayfs`, `cifs_smb`
  - **Gaming, Containers & OTG**: `ntsync` (`/dev/ntsync` NT sync driver via `config/optional-patches.json` + `scripts/apply_optional_patches.py`), `gamepads` (Xbox / Sony DualShock & DualSense / Nintendo Switch), `uinput_uhid` (scrcpy / Moonlight virtual HID), `hid_gadget` (USB HID / NetHunter), `docker_lxc`, `usb_serial` (CH341 / CP210x / FTDI / PL2303), `usb_eth` (CDC/NCM/RNDIS/RTL8152/AX88179)
- **Custom & Optional Patches (`patches/`, `config/optional-patches.json`, `scripts/apply_optional_patches.py`)**: Drop `.patch` files into `patches/common/` or `patches/<source_key>/` for automatic application, or register opt-in backports in `config/optional-patches.json` under `patches/optional/`. `check-updates.yml` runs `scripts/check_patch_conflicts.py` daily across both local and optional patches to catch upstream drift early.
- **In-App OTA (`scripts/generate_ota_json.py`)**: Every GitHub Release automatically uploads `ota.json` (and per-variant `ota-*.json` for multi-ZIP releases) formatted for **Franco Kernel Manager**, **SmartPack-Kernel Manager**, and **Horizon Kernel Flasher**.
- **Opt-In Fastboot `boot.img` (`scripts/make_boot_img.py`)**: Toggle `build_boot_img=true` in any build workflow to also package a verified AOSP **GKI v4** header-only `boot.img` + `.sha256` (no ramdisk; suitable for GKI 2.0 devices such as `marble`). For daily flashing across different ROMs, **AnyKernel3 ZIP is still recommended** because it preserves your ROM's original boot header metadata.

---

## Speed, Cache, Reliability & Provenance

- **Turbo `ccache` (4 GB + Toolchain Split)**: `ccache` is sized to `4G` with `CCACHE_BASEDIR`, `CCACHE_SLOPPINESS=file_macro,time_macros,include_file_mtime,include_file_ctime`, zstd compression (`compression_level=6`), and per-toolchain `ccache-v2-...-<toolchain>-...` cache keys so switching toolchains never thrashes another compiler's cache.
- **Runner Disk Maximizer & OOM Protection (`.github/actions/runner-setup`)**: Uses parallel `rmz` deletion (`config/runner.json`) to reclaim unused SDKs/toolcaches (`.NET`, Android SDK, Haskell, CodeQL, Boost, Swift, browsers), configures up to 24 GB swapfile (`20 GB` ThinLTO / `24 GB` Full LTO / `8 GB` no-LTO, prioritizing `zram0`), and shields the GitHub runner agent (`oom_score_adj = -1000`).
- **Full LTO + KCFI Fixup on Linux 6.6**: `scripts/apply_kcfi_full_lto.py` automatically moves arm64 `cpu_replace_ttbr1()` out-of-line under `lto=full` + `CONFIG_CFI_CLANG=y` to prevent Clang linker errors.
- **Checksum-Verified Downloads**: All URL toolchains and `HDiffPatch v4.12.2` (`432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a`, configured in `config/runner.json`) are SHA-256 verified before extraction.
- **Flexible `uname_run_id` Presets**: `auto` (source default: clean on GKI 6.6, `-ab<run_id>` on 5.10), `ab`, `dirty`, `run`, `date`, `off`, or custom text.
- **First-Install Flashable Restore ZIP, Opt-In Post-Boot Tweaks, KMI Guard & Major Version Hard-Block**: On the first install over a stock/other kernel, `ak3/anykernel.sh` and `ak3/anykernel-patch.sh` automatically package your original kernel into a self-contained flashable **`/sdcard/<device>-kernel-backup/restore-kernel-<device><slot>-<timestamp>.zip`** (like Melt/Bouquet — flash directly in Recovery or any kernel flasher without fastboot/PC, and automatically skipped when the device is already running a kernel from this builder or already has a backup). The installer also requires explicit **Vol+** confirmation before flashing across Linux major series (`5.10 -> 6.6`), bundles the NTSYNC auto-permission boot script automatically whenever `CONFIG_NTSYNC=y`, and optionally offers **Vol+/Vol-** post-boot KMI-safe tweaks (MGLRU, TCP BBR, ZRAM `zstd`/`lz4` in `/data/adb/service.d/kb-tweaks.sh`) when opted in via **`post_boot_tweaks=true`** at build time (default `false`; silently cleaned up on restore or switching to kernels without them). Multi-variant `image-menu` builds also run `scripts/check_kmi_symvers.py` to flag exported symbol CRC changes between Stock and KSU/SUSFS variants.
- **Shared Release Action, SLSA Attestations, Release Diff & Inter-Release Changelog**: All 5 build workflows share `.github/actions/publish-release/action.yml` to sign ZIP/`boot.img` outputs with **SLSA Build Provenance** (`actions/attest@v4`, verifiable via `gh attestation verify`), generate `ota.json`, compare `Image` size, `.ko`/DTB counts, and key `.config` flags against the previous release, and append a collapsible inter-release kernel commit changelog (`scripts/diff_release_audit.py`). Every build also writes `build-manifest.json`, `build-info.txt`, `reproduce.json` (used by `reproduce.yml`), `kernel-audit.json`, `build-stats.json`, `kernel-changelog.txt`, and `.sha256`.

---

## Telegram Notifications

Add these repository secrets in GitHub to receive build-start alerts and finished build summaries (plus the flashable ZIP whenever it is 50 MB or smaller):
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID` *(public channel or chat for finished ZIP releases; comma-separated list supported; append `:<topic_id>` such as `-1001234567890:42` for a forum supergroup topic)*
- `TELEGRAM_ADMIN_CHAT_ID` *(optional secret or variable — routes `Build started`, `Build failed`, `Build cancelled`, `preflight`, `auto-retry`, `check-updates`, `dry-run`, and admin `weekly-digest` alerts to your private admin chat, plus sends a concise completion DM on build success without re-uploading the ZIP; `preflight` and `auto-retry` strictly require `TELEGRAM_ADMIN_CHAT_ID` and refuse to fall back to public `TELEGRAM_CHAT_ID`)*
- `TELEGRAM_TOPIC_ID` *(optional secret or repository variable for a default forum `message_thread_id`)*

Optional repository variables:
- `TELEGRAM_NOTIFY_START` — set to `false` to mute the `Build started` notification sent when build workflows begin (default `true`).
- `TELEGRAM_ADMIN_NOTIFY_SUCCESS` — set to `false` to disable the personal completion DM to `TELEGRAM_ADMIN_CHAT_ID` on successful builds (default `true`).
- `WEEKLY_DIGEST_ENABLED` — set to `true` to enable automatic Sunday **Weekly Upstream Digest** posts in Telegram (default `false`).
- `TELEGRAM_AUTO_PIN` — automatically silent-pin the latest successful build message in Telegram (default `true`; set to `false` to disable).
- `TELEGRAM_PIN_MODE` — choose pinned message behavior for promoted channel releases: `index` (maintains a single live ROM/manager index post, default), `latest` (pins the newest promoted file post), or `off`.
- `TELEGRAM_INDEX_TITLE` — custom heading for the pinned Telegram channel index message managed by `telegram_channel_manager.py`.
- `TELEGRAM_UNPIN_PREVIOUS` — set to `true` to automatically unpin older non-index release pins when promoting a newer release (default `false`).
- `TELEGRAM_HASHTAGS` — append 1-line clickable ROM/feature hashtags (e.g. `#marble #aospa #ksu #susfs #ntsync`) to successful build captions (default `true`; set to `false` to disable).
- `TELEGRAM_TOPIC_MAP` — route different sources to dedicated forum topics (e.g. `aospa-shadedark=12,evolutionx=34,melt=56,bouquet=78`).
- `TELEGRAM_INLINE_BUTTONS` — set to `false` to disable inline URL buttons (`[Releases]` / `[Hub]` / `[Run Logs]`) on private admin DMs and start/failure alerts (public channel posts never include GitHub/Hub link buttons; default `true`).
- `KERNEL_HUB_URL` — your GitHub Pages Kernel Hub URL to include a `[Hub]` inline button.
- `TELEGRAM_SEND_ZIP=false` — send text-only notifications without uploading the ZIP.
- `TELEGRAM_PROMOTE_ONLY` — set to `true` to hold every build's initial ZIP in Admin DM with an automatic **Promote to Public** button (default `false`: follows `draft_release=true` per build).
- `AUTO_RETRY_ENABLED` / `AUTO_RETRY_FALLBACK_THIN` — control automatic recovery on runner disconnect/OOM (`auto-retry.yml`; both default `true`; set `AUTO_RETRY_FALLBACK_THIN=false` to keep `lto=full` on retry).

> Want to trigger builds (with `device=` support), run `/preflight`, `/diff`, `/dryrun`, manage `/queue`, trigger `/rollback`, check `/latest` releases, `/rebuild`, monitor `/status`, view `/id`, and `/cancel` runs directly from Telegram? See the free, stateless Cloudflare Workers bot in [`bot/README.md`](bot/README.md) ([Bahasa Indonesia](bot/README.id.md)) — auto-deployed via `CLOUDFLARE_API_TOKEN` (secret), `CLOUDFLARE_ACCOUNT_ID`, and optional `CLOUDFLARE_WORKER_NAME`.

---

## Maintenance & Local Testing

### Private Core Repo Architecture (`scripts/`)
All build and automation scripts (`scripts/*` and `scripts/lib/*`) live in the private repository **`tekocheng/kernel-builder-core`** and are gitignored in this public repository (`/scripts/`). Every workflow runs `.github/actions/fetch-core` immediately after checkout to verify repository ownership and hydrate `./scripts/` using `secrets.CORE_REPO_TOKEN`. `scripts/create_auto_pr.sh` also explicitly blocks staging `scripts/` or `.private-core/` paths into any public Auto-PR.

### Updating SUSFS Stable
`check-updates.yml` automatically detects new `simonpunk/susfs4ksu` stable releases and opens/updates a PR for `config/patch.json` (enable **Allow GitHub Actions to create and approve pull requests** under *Settings → Actions → General*). Manual updates only require editing `config/patch.json`.

### Adding a Device, Kernel Source, Root Manager, or Toolchain
1. **New device**: run **Actions → Add Device (Auto-PR)** (`add-device.yml`) and pick a SoC template from `config/device-templates.json` (`sm8450-gki-5.10`, `sm8550-gki-5.15`, `sm8650-gki-6.1`, `generic-gki-6.6`, or `single-defconfig`) — it generates `config/devices/<codename>.env`, syncs workflow dropdowns, Bot `DEVICES`, and Web Kernel Hub selects, validates, and opens a PR.
2. **New kernel source, root manager, or toolchain**: run **Add Kernel Source (Auto-PR)** (`add-source.yml`), **Add Root Manager (Auto-PR)** (`add-manager.yml`), or **Update Toolchain (Auto-PR)** (`update-toolchain.yml`), or edit `config/*.json` directly.
3. **Local testing**: hydrate `scripts/` from your local `kernel-builder-core` clone into this repo (ignored by Git), then run the validation suite before pushing:

```bash
cp -a ../kernel-builder-core/scripts ./scripts
python3 scripts/validate.py
python3 -m unittest discover -s tests -v
node --check bot/worker.js docs/app.js
bash -n scripts/*.sh scripts/lib/*.sh
shellcheck -x -S warning -e SC2154 scripts/*.sh
```

---

## Common Issues & Quick Fixes

| What you see in the log | Cause & Fix |
| --- | --- |
| `CORE_REPO_TOKEN is missing` / `Unauthorized fork detected` | `.github/actions/fetch-core` protects the private core build scripts. Ensure you are running on the authorized upstream repository with a Fine-grained PAT (`Contents: Read-only` on `kernel-builder-core`) saved as `secrets.CORE_REPO_TOKEN`. |
| `Unable to fetch ... @ ...` | Branch, tag, or commit typo. Double-check `source_ref`, `manager_ref`, or `ksu_ref`. |
| `SUSFS ... patch does not apply` | Upstream backports drifted from GKI context. Run `preflight.yml` to inspect exact hunks, keep `susfs_compat_fixup` enabled (`scripts/apply_susfs_compat.py`), or switch to `susfs=stable` (which also pins official KernelSU). |
| `undefined symbol: __kcfi_typeid_idmap_cpu_replace_ttbr1` | Clang Full LTO + KCFI inline-symbol issue on 6.6. Handled automatically by `scripts/apply_kcfi_full_lto.py`, or switch to `lto=thin`. |
| `CONFIG_NOMOUNT=y did not stay enabled` | `olddefconfig` dropped NoMount. Check that the NoMount patch supports your kernel tree. |
| Runner OOM / killed during `lto=full` | Linker exceeded runner RAM + swap. Switch to `lto=thin` (or let `auto-retry.yml` auto-fallback). |
| `config/devices/marble.env` missing | Ensure `config/devices/marble.env` (or `.conf`) is tracked in Git and not ignored. |

---

## Credits

This repository automates and connects the work of the developers and projects below. Full credit goes to the original authors:

- **Kernel sources**:
  - [aospa-shadedark](https://github.com/aospa-shadedark) (with [pa-gr](https://github.com/pa-gr) tooling)
  - [LineageOS](https://github.com/LineageOS)
  - [crdroidandroid](https://github.com/crdroidandroid)
  - [aosp-pablo](https://github.com/aosp-pablo)
  - [dhanush281](https://github.com/dhanush281)
  - [Evolution-X-Devices](https://github.com/Evolution-X-Devices)
  - [tgiraud2007](https://github.com/tgiraud2007)
  - [Pzqqt](https://github.com/Pzqqt)
- **Root managers & kernel patches**:
  - [tiann/KernelSU](https://github.com/tiann/KernelSU)
  - [pershoot/KernelSU-Next](https://github.com/pershoot/KernelSU-Next)
  - [SukiSU-Nova/SukiSU-Nova](https://github.com/SukiSU-Nova/SukiSU-Nova)
  - [Baka-SU/BakaSU](https://github.com/Baka-SU/BakaSU)
  - [simonpunk/susfs4ksu](https://gitlab.com/simonpunk/susfs4ksu)
  - [maxsteeel/nomount](https://github.com/maxsteeel/nomount)
  - [ravindu644/Droidspaces-OSS](https://github.com/ravindu644/Droidspaces-OSS)
- **Toolchains & packaging**:
  - [Google Android Clang prebuilts](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86)
  - [LLVM Project](https://github.com/llvm/llvm-project) & [kernel.org LLVM slim](https://mirrors.edge.kernel.org/pub/tools/llvm/files/)
  - [osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3) & [Pzqqt/AnyKernel3](https://github.com/Pzqqt/AnyKernel3)
  - [sisong/HDiffPatch](https://github.com/sisong/HDiffPatch)
