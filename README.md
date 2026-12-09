# Kernel Builder for Poco F5 / Redmi Note 12 Turbo (`marble` / `marblein`)

[![Validate Builder](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml/badge.svg)](https://github.com/tekocheng/kernel-builder/actions/workflows/validate.yml)
[![License: WTFPL](https://img.shields.io/badge/License-WTFPL-blue.svg)](LICENSE)

Automated GitHub Actions kernel builder for **Poco F5 / Redmi Note 12 Turbo** (`marble` / `marblein`, SM8450 / SM7475). Supports AOSP (including `Bouquet`), LineageOS, Evolution X (Linux 6.6), and HyperOS (`Melt`) trees, multiple root managers with optional **SUSFS**, **NoMount**, and **Droidspaces** patches, plus flashable **AnyKernel3** single-image or interactive **HDiffPatch** menu ZIPs.

---

## Quick Start & Workflows

1. Open the **Actions** tab on GitHub.
2. Pick the workflow that matches your ROM and build style:

| Workflow | File | Purpose |
| --- | --- | --- |
| **Build Kernel AOSPA** | `build-aospa.yml` | Standalone single-job preset for Paranoid Android (`aospa-shadedark`) with optional `source_ref` override and AOSPA `uname` formatting. |
| **Build Kernel Advanced** | `build-advanced.yml` | Standalone full-control builder for all AOSP/LOS presets (`config/sources.json`), multi-manager `image-menu`, `full` techpack modules, toolchains, LTO, SUSFS, NoMount, and Droidspaces. |
| **Build Kernel Custom** | `build-custom.yml` | Standalone builder for any external repo manifest or Git kernel repository (`owner/repo#branch`) with multi-manager `image-menu`, `full` modules, SUSFS, NoMount, and Droidspaces. |
| **Build Kernel Bouquet / Melt** | `build-pzqqt.yml` | Unified workflow for `Pzqqt/android_kernel_xiaomi_marble` (`bouquet_ci` for AOSP via `Pzqqt/AnyKernel3@Marble-Bouquet`, or `melt-rebase-4LazyGoogle` for HyperOS via `osm0sis/AnyKernel3` + HDiffPatch menu). Shares `config/patch.json`, `config/toolchains.json`, and `config/runner.json`. |
| **Validate Builder** *(auto)* | `validate.yml` | Runs `scripts/validate.py`, unit tests, `bash -n`, `shellcheck`, and Python bytecode checks on every push and PR. |
| **Check SUSFS Stable Updates** *(daily)* | `check-updates.yml` | Checks `simonpunk/susfs4ksu` branches and synced KernelSU commits against `config/patch.json`, reports updates in Step Summary and Telegram, and optionally opens/updates an automated Pull Request. |
| **Cleanup** *(daily)* | `cleanup.yml` | Trims old workflow runs and stale `ccache` entries while keeping the newest cache per source and preserving toolchain caches. |

3. Fill in your options and click **Run workflow**.
4. When finished, inspect the provenance table directly in the run's **Summary** tab, download the flashable ZIP from **Artifacts** (retained for 14 days), or grab it from **Telegram** / **Draft Releases**.

---

## How the Build Stages Work

Each workflow splits compilation into clear Actions steps so failures are immediately visible:

### `image-only` and `full` (AOSPA, Advanced, Custom)
1. **Prepare & Fetch**: generates `plan.env`, installs host packages, clones the kernel tree (in parallel for repo manifests), and unpacks/verifies the toolchain.
2. **Patch NoMount** *(skipped when `nomount=none` or `builtin_nomount=true`)*: runs the NoMount setup script and verifies `CONFIG_NOMOUNT=y` stays enabled.
3. **Patch Droidspaces** *(skipped unless `droidspaces=true`)*: applies GKI kABI padding relocations (`scripts/apply_droidspaces.py`) and enables ABI-safe container options (`CONFIG_SYSVIPC`, `CONFIG_POSIX_MQUEUE`, `CONFIG_IPC_NS`, `CONFIG_PID_NS`, `CONFIG_DEVTMPFS`, `CONFIG_USER_NS`, NAT66/UFW/Fail2ban/tmpfs ACL). Bouquet and Melt already include Droidspaces upstream.
4. **Patch SUSFS** *(skipped when `susfs=none`)*: fetches `susfs4ksu`, runs `scripts/apply_susfs_compat.py` if upstream backports drift, and applies kernel + manager SUSFS patches.
5. **Build Kernel**: compiles `Image` (plus DTBs and 17 SM8450 techpack modules in `full` mode), packs AnyKernel3 ZIP, writes `build-manifest.json`, and posts the GitHub Step Summary table.

### `image-menu` (Advanced & Custom)
1. **Prepare & Fetch** → **Patch NoMount (Menu)** → **Build Kernel (Stock)** (`CONFIG_KSU=n` baseline `Image`).
2. **Per-Manager Builds** *(only for checked managers)*: builds plain `<Manager>` and `<Manager> + SUSFS` variants sequentially and computes SHA-1-verified HDiffPatch binary diffs (`bs_patches/*.p`).
3. **Package Menu ZIP & Metadata**: bundles Stock `Image` + `bs_patches/*.p` + `anykernel-patch.sh` (Vol+ / Vol- selector in recovery or kernel flasher) into one compact ZIP.

### Pzqqt `Bouquet / Melt` (`build-pzqqt.yml`)
1. Resolves variant defaults, `susfs` channel (`latest`, `stable`, or `none`) from `config/patch.json`, selected `toolchain` (default `llvm-slim-23.1.7`, configurable across all `config/toolchains.json` entries with shared extracted directory caching), and HDiffPatch from `config/runner.json`.
2. Compiles Stock + modules, plain KernelSU (`ksu_ref`), and optional KernelSU + SUSFS (automatically pinning official `tiann/KernelSU` when `susfs=stable` is selected and `ksu_ref` is left at `main`, re-applying `patches/` cleanly across variants, and verifying `CONFIG_KSU` / `CONFIG_KSU_SUSFS` post-`olddefconfig`).
3. Packages `Bouquet-Kernel-*.zip` (`Pzqqt/AnyKernel3@Marble-Bouquet`) or `Melt-marble-*-multi.zip` — with `melt_release_zip_url=auto` by default, automatically searching your own repository's GitHub Releases (preferring tag `melt-seed` and matching `Melt*.zip` / `Glow*.zip`, or optional `vars.MELT_RELEASE_ZIP_URL`) before falling back to `Pzqqt/android_kernel_xiaomi_marble` to enable full `Pzqqt/AnyKernel3@Marble-Melt` (real HyperOS modules, DTB/DTBO, and `vmlinux.symvers` kABI simulation via `scripts/prepare_marble_melt.py`), or gracefully falling back to `osm0sis/AnyKernel3` boot-image menu mode when no seed release is published (set `melt_release_zip_url=none` to force `osm0sis/AnyKernel3`). Posts the GitHub Step Summary table.

---

## Included Kernel Sources

### AOSP / LineageOS Presets (`config/sources.json`)

| Key | Repository / Branch | Fetch | Target ROM | Default Toolchain (`auto`) | Notes |
| --- | --- | --- | --- | --- | --- |
| `aospa-shadedark` | `aospa-shadedark/kernel_manifest` (`calcite-xiaomi-sm8450`) | `manifest` | Paranoid Android (Calcite) | `android-r596125` | Skips manifest prebuilt clang/gcc; uses selected toolchain. |
| `infinityx` | `aosp-pablo/android_kernel_xiaomi_sm8450` (`17`) | `git` | InfinityX / AOSP | `android-r596125` | Includes `17` modules & devicetrees. |
| `lineage` | `LineageOS/android_kernel_xiaomi_sm8450` (`lineage-24.0`) | `git` | Official LineageOS | `android-r596125` | Includes `lineage-24.0` modules & devicetrees. |
| `shinkai` | `nekoshirro/platform_kernel_xiaomi_marble` (`17`) | `git` | AOSP / Shinkai Project | `alchemist-llvm-23` | `builtin_nomount: true`; modules/DTs on branch `16`. |
| `lunaris` | `dhanush281/android_kernel_xiaomi_sm8450` (`5.10.276`) | `git` | Lunaris AOSP | `android-r596125` | Backported 5.10.276 (`apply_susfs_compat.py` handles SUSFS context). |
| `evolutionx` | `Evolution-X-Devices/kernel_xiaomi_sm8450` (`cnb-6.6`) | `git` | Evolution X (WIP Linux 6.6) | `android-r510928` | `susfs_branch: gki-android15-6.6`; auto KCFI fixup under Full LTO. |

### Pzqqt Sources (`build-pzqqt.yml`)

| Variant | Repository / Branch | Packaging | Target ROM | Toolchain |
| --- | --- | --- | --- | --- |
| `bouquet` | `Pzqqt/android_kernel_xiaomi_marble` (`bouquet_ci`) | `Pzqqt/AnyKernel3` (`Marble-Bouquet`, DTB + modules) | AOSP | `llvm-slim-23.1.7` |
| `melt` | `Pzqqt/android_kernel_xiaomi_marble` (`melt-rebase-4LazyGoogle`) | `Pzqqt/AnyKernel3` (`Marble-Melt`, modules + DTB) when `melt_release_zip_url=auto` finds a `melt-seed` / `Melt*.zip` / `Glow*.zip` release in this repo (or Pzqqt), falling back to `osm0sis/AnyKernel3` (`master` boot-image menu) | HyperOS | `llvm-slim-23.1.7` |

> **Match your ROM:** Flash AOSP/LOS kernels (including `bouquet`) only on AOSP/LOS-based ROMs, and `melt` only on HyperOS.

---

## Compiler Toolchains (`config/toolchains.json`)

| Key | Source | Verification | `max_jobs` | Notes |
| --- | --- | --- | --- | --- |
| `android-r510928` | Google AOSP `android15-release` (`clang-r510928`, Clang 18.0.0) | Sparse Git checkout | `auto` | Official Android 15 GKI 6.6 compiler; default for `evolutionx`. |
| `android-r596125` *(default)* | Google AOSP `main-kernel` (`clang-r596125`) | Sparse Git checkout | `auto` | Default for AOSP, LineageOS, InfinityX, and Lunaris. |
| `android-r614150` | Google AOSP `main-kernel` (`clang-r614150`, Clang 23.0.1) | Sparse Git checkout | `auto` | Newer AOSP Clang 23 toolchain; opt-in via dropdown. |
| `llvm-23.1.7` | GitHub `llvm/llvm-project` release (`23.1.7`) | Pinned SHA-256 | `2` | Capped make jobs to stay inside 16 GB runner RAM. |
| `llvm-slim-23.1.7` | `mirrors.edge.kernel.org` slim LLVM `23.1.7` | Pinned SHA-256 | `2` | Smaller kernel-focused archive; default for Bouquet & Melt. |
| `alchemist-llvm-23` | `nekoshirro/Alchemist-LLVM` (`lto-20261105`, Clang 23.0.1) | Pinned SHA-256 | `2` | Default for `shinkai`. |

---

## Root Managers, SUSFS, NoMount & Droidspaces

- **Managers (`config/managers.json`)**:
  - `kernelsu` (`tiann/KernelSU`, `main`) — Official KernelSU.
  - `kernelsu-next` (`pershoot/KernelSU-Next`, `dev-susfs`) — Carries built-in manager-side KSU_SUSFS.
  - `sukisu-nova` (`SukiSU-Nova/SukiSU-Nova`, `main`; switches to `builtin` when SUSFS is enabled).
  - `bakasu` (`Baka-SU/BakaSU`, `main`) — Carries built-in manager-side KSU_SUSFS.
- **SUSFS (`config/patch.json`)**: `none`, `latest` (branch tip of `gki-android12-5.10` or `gki-android15-6.6`), or `stable` (pinned commit per branch in `config/patch.json`).
  - **Automatic official KernelSU pinning on `susfs=stable`**: When `susfs=stable` is chosen, official `kernelsu` automatically checks out the matching upstream KernelSU commit (`ksu_refs` per branch in `config/patch.json`) on SUSFS-enabled variants. In `image-menu` and `build-pzqqt.yml`, the plain non-SUSFS KernelSU variant stays on `main` while only `KernelSU + SUSFS` switches to the pinned commit. Forks (`kernelsu-next`, `sukisu-nova`, `bakasu`) are untouched, and any explicit manual `manager_ref` / `ksu_ref` always takes precedence.
- **NoMount (`config/patch.json`)**: `none`, `dev`, or `stable` (`v2.3.1`). Skipped automatically on `shinkai` (`builtin_nomount: true`).
- **Droidspaces (`scripts/apply_droidspaces.py`)**: Opt-in GKI kABI-safe container patches (`droidspaces=true`) based on the official Droidspaces kernel configuration guide.
- **Extra Kconfig (`config/kconfig-presets.json` & `scripts/apply_extra_kconfig.py`)**: Optional `extra_kconfig` input available across all build workflows supporting config-driven shorthand presets (`bbr`, `westwood`, `ntfs3`, `exfat`, `erofs`, `lz4`, `zstd`, `wireguard`, `bpf_jit`, `f2fs_compress`, `ttl_hl`, `zram_writeback`, `tmpfs_xattr`, `overlayfs`) and validated `CONFIG_NAME=y|n|m|<int>|"<str>"` overrides applied safely via `scripts/config` before `olddefconfig`, then verified post-`olddefconfig` (`--verify`) with kept/dropped status reported in warnings, Step Summary, Draft Releases, and Telegram.
- **Custom Local Patches (`patches/` & `scripts/apply_custom_patches.py`)**: Optional unified diffs placed in `patches/common/*.patch` or `patches/<source_key>/*.patch` are automatically applied (idempotently) before compilation and recorded in provenance metadata. See `patches/README.md`.

---

## Speed, Cache, Reliability & Provenance

- **GitHub 10 GB cache discipline**: `ccache` is capped at `2G`, while `cleanup.yml` runs daily to prune old `ccache` entries and keep `toolchain-v1-*` warm.
- **Parallel manifest clones**: Repo manifest builds clone projects with `MANIFEST_FETCH_JOBS=4`.
- **Full LTO + KCFI fixup on Linux 6.6**: When building 6.6 trees (such as Evolution X `cnb-6.6`) with `lto=full` and `CONFIG_CFI_CLANG=y`, `scripts/apply_kcfi_full_lto.py` automatically moves arm64 `cpu_replace_ttbr1()` out-of-line from `mmu_context.h` into `mmu.c` to prevent Clang Full LTO `undefined symbol: __kcfi_typeid_idmap_cpu_replace_ttbr1` linker errors.
- **Thin LTO recommended for `image-menu`**: Multi-manager menus link several kernels back-to-back in one job; `lto=thin` avoids OOM and timeouts.
- **Checksum-verified downloads**: All URL toolchains and `HDiffPatch v4.12.2` (`432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a`, configured in `config/runner.json`) are SHA-256 verified before extraction.
- **Structured Step Summaries, Reproducible Recipes, Kernel Audit, Build Stats & Failure Diagnostics**: Every completed workflow writes `build-manifest.json`, `build-info.txt`, `reproduce.json` (ready-to-run `gh workflow run` command & JSON inputs with pinned commit SHAs, also shown in Step Summary), `kernel-audit.json` (Image size, menu diff sizes, `.ko`/DTB counts, and key `.config` flags via `scripts/audit_kernel.py`), `build-stats.json` (compile duration and `ccache` hit rate via `scripts/record_build_stats.py`), `.sha256`, and a structured Markdown table in `$GITHUB_STEP_SUMMARY` & Draft Releases. On failure, `scripts/extract_build_error.py` surfaces compact error excerpts directly in Step Summary and Telegram.
- **One-Time Clean Boot Backup on Device**: `ak3/anykernel.sh` and `ak3/anykernel-patch.sh` back up `/sdcard/marble-kernel-backup/boot-marble<slot>-<timestamp>.img` on the first flash and skip creating duplicate backups when a backup for the active slot already exists, preserving the original clean boot image without filling internal storage.
- **CI Guardrails & Upstream Monitor**: `validate.yml` verifies config schemas (including `config/runner.json` and `config/kconfig-presets.json`), workflow dropdown sync, unit tests, `bash -n`, `shellcheck -x -S warning`, and `actionlint` (SHA-256 verified). `check-updates.yml` checks SUSFS stable pins (with optional Auto-PR) and monitors upstream toolchains, kernel source HEADs, and Melt releases (`scripts/check_upstream_updates.py`). `.github/dependabot.yml` keeps GitHub Actions versions updated weekly.

---

## Telegram Notifications

Add these repository secrets in GitHub to receive build summaries (and the flashable ZIP whenever it is 50 MB or smaller):
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID` *(comma-separated list supported for multiple chats/channels; append `:<topic_id>` such as `-1001234567890:42` to target a specific forum supergroup topic)*
- `TELEGRAM_TOPIC_ID` *(optional secret or repository variable for a default forum supergroup `message_thread_id`)*

Set repository variable `TELEGRAM_SEND_ZIP=false` if you prefer text-only notifications.

---

## Maintenance & Local Testing

### Updating SUSFS Stable
When `simonpunk/susfs4ksu` publishes a new stable commit, `check-updates.yml` automatically detects it and can open/update a Pull Request for `config/patch.json` (enable **Allow GitHub Actions to create and approve pull requests** under *Settings → Actions → General* for Auto-PR). To update manually, **you only need to edit `config/patch.json`**:
1. Update `susfs.channels.stable.ref` and `refs["gki-android12-5.10"]` / `refs["gki-android15-6.6"]`.
2. Update `ksu_ref` and `ksu_refs[...]` with the `Latest synced KernelSU commit` listed in the SUSFS release commit message.
3. No script or unit test edits are required—both `build-advanced.yml` and `build-pzqqt.yml` pick up the new pins automatically.

### Adding a Kernel Source or Toolchain
1. Add the new entry to `config/sources.json` or `config/toolchains.json` (include a 64-hex `sha256` for archive URLs).
2. Add the new key to the matching workflow `options:` dropdowns in `.github/workflows/`.
3. Run the local validation suite before pushing:

```bash
python3 scripts/validate.py
python3 -m unittest discover -s tests -v
shellcheck -x -S warning -e SC2154 scripts/*.sh
```

---

## Common Issues & Quick Fixes

| What you see in the log | Cause & Fix |
| --- | --- |
| `Unable to fetch ... @ ...` | Branch, tag, or commit typo. Double-check `source_ref`, `manager_ref`, or `ksu_ref`. |
| `SUSFS ... patch does not apply` | Upstream backports drifted from GKI context. Keep `susfs_compat_fixup` enabled (`scripts/apply_susfs_compat.py`) or switch to `susfs=stable` (which also pins official KernelSU). |
| `undefined symbol: __kcfi_typeid_idmap_cpu_replace_ttbr1` | Clang Full LTO + KCFI inline-symbol issue on 6.6. Handled automatically by `scripts/apply_kcfi_full_lto.py`, or switch to `lto=thin`. |
| `CONFIG_NOMOUNT=y did not stay enabled` | `olddefconfig` dropped NoMount. Check that the NoMount patch supports your kernel tree. |
| Runner OOM / killed during `lto=full` | Linker exceeded runner RAM + swap. Switch to `lto=thin`. |
| `config/devices/marble.env` missing | Ensure `config/devices/marble.env` (or `.conf`) is tracked in Git and not ignored. |

---

## Credits

This repository automates and connects the work of the developers and projects below. Full credit goes to the original authors:

- **Kernel sources**:
  - [aospa-shadedark](https://github.com/aospa-shadedark) (with [pa-gr](https://github.com/pa-gr) tooling)
  - [LineageOS](https://github.com/LineageOS)
  - [aosp-pablo](https://github.com/aosp-pablo)
  - [nekoshirro](https://github.com/nekoshirro)
  - [Evolution-X-Devices](https://github.com/Evolution-X-Devices)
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
  - [nekoshirro/Alchemist-LLVM](https://github.com/nekoshirro/Alchemist-LLVM)
  - [osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3) & [Pzqqt/AnyKernel3](https://github.com/Pzqqt/AnyKernel3)
  - [sisong/HDiffPatch](https://github.com/sisong/HDiffPatch)
- **Builder references**:
  - [mohdakil2426/marble-kernel-builder](https://github.com/mohdakil2426/marble-kernel-builder)
  - [bryanyee33/aospa-gki-kernel-build](https://github.com/bryanyee33/aospa-gki-kernel-build)
  - [aosp-pablo/KernelSU-Next-marble](https://github.com/aosp-pablo/KernelSU-Next-marble)
