# Android Kernel Builder (Poco F5 / Redmi Note 12 Turbo)

GitHub Actions setup for compiling **Poco F5 / Redmi Note 12 Turbo** (`marble` / `marblein`) kernels and packing them straight into flashable **AnyKernel3** ZIPs.

All kernel sources, root managers, toolchains, and device settings live inside `config/`. Head to the **Actions** tab, pick the options you want, and let GitHub handle the rest.

> **Note:** Out of the box this is set up for `marble`. If you want to build for another device, add a `config/devices/<name>.conf` file (older `.env` files still work too), add the device to the workflow dropdowns, and check the AnyKernel3 device properties.

## What it does

- Compiles the `Image` target and automatically picks up `Image`, `Image.gz`, or `Image.gz-dtb`.
- Packs a flashable **AnyKernel3** ZIP checked for `marble` / `marblein` that flashes to **`boot`** and backs up your current boot image first.
- Runs on free GitHub-hosted `ubuntu-latest` runners, so you do not need a local build box.
- In the default **`image-menu`** mode, all the root managers you pick go into **one ZIP** (choose which one to flash with Volume+ / Volume-). In **`image-only`** or **`full`** mode, each combo gets its own ZIP.
- Writes `build-manifest.json`, `build-info.txt`, and `project-commits.tsv` alongside the ZIP so you can always see the exact kernel, manager, SUSFS, NoMount, and toolchain commits used.

## Running a build on GitHub Actions

1. Fork or push this repo to your GitHub account.
2. Open the **Actions** tab and pick a workflow:
   - **Build Kernel**: simple form for building one manager (`image-only`).
   - **Build Kernel Advanced**: full control. Pick several managers at once (`image-menu`), override `source_ref` or `manager_ref`, toggle `ccache`, run `build_scope=full`, and tweak LTO or uname flags.
   - **Build Kernel Custom**: point it at your own repo manifest or kernel git URL (`owner/repo#branch`).
   - **Build Kernel Bouquet / Melt**: unified workflow (`build-pzqqt.yml`) for `Pzqqt/android_kernel_xiaomi_marble` (`bouquet_ci` packed with `Pzqqt/AnyKernel3@Marble-Bouquet`, or `melt-rebase-4LazyGoogle` packed with `osm0sis/AnyKernel3` + HDiffPatch menu because `Pzqqt/AnyKernel3@Marble-Melt` only carries placeholder dummy files), with optional custom `uname` (`kernel_name`) and `susfs_compat_fixup`.
3. Fill in your options and click **Run workflow**.
4. When it finishes, grab the ZIP from **Artifacts** (kept for 14 days) or check **Telegram** if you set up a bot.

## How the build stages work

Rather than lumping everything into one huge `Build` step, each run is broken into smaller stages in the Actions log so it is obvious where something broke:

### `image-only` and `full`
1. **Prepare & Fetch**: generate `plan.env`, install packages once, clone the source (in parallel for repo manifests), and unpack the toolchain.
2. **Patch NoMount** *(skipped when `nomount=none`)*: run the NoMount setup script and make sure `CONFIG_NOMOUNT=y` sticks.
3. **Patch Droidspaces** *(skipped unless `droidspaces=true`)*: apply the official Droidspaces GKI kABI padding patches (`scripts/apply_droidspaces.py`) and enable the ABI-safe GKI options (`CONFIG_SYSVIPC`, `CONFIG_POSIX_MQUEUE`, `CONFIG_IPC_NS`, `CONFIG_PID_NS`, `CONFIG_DEVTMPFS`, `CONFIG_USER_NS`, NAT66/UFW/Fail2ban/tmpfs ACL). Bouquet and Melt already ship with Droidspaces enabled upstream.
4. **Patch SUSFS** *(skipped when `susfs=none`)*: pull `susfs4ksu` and apply the kernel and manager SUSFS patches.
5. **Build Kernel**: compile the kernel (plus modules and DTBs in `full` mode), pack the AnyKernel3 ZIP, and save the build info files.

### `image-menu` (Advanced & Custom)
1. **Prepare & Fetch**: clone the tree and set up the toolchain.
2. **Patch NoMount (Menu)** *(skipped when `nomount=none`)*: patched before the stock build so every variant in the menu gets it.
3. **Build Kernel (Stock)**: compile a clean stock `Image` (`CONFIG_KSU=n`) to use as the diff base.
4. **Per-Manager Builds** *(only runs for the managers you ticked)*:
   - **Build KernelSU** & **Build KernelSU + SUSFS**
   - **Build KernelSU-Next** & **Build KernelSU-Next + SUSFS**
   - **Build SukiSU Nova** & **Build SukiSU Nova + SUSFS**
   - **Build BakaSU** & **Build BakaSU + SUSFS**
5. **Package Menu ZIP & Metadata**: pack the stock `Image` together with the binary diffs (`bs_patches/*.p`) into one flashable menu ZIP.

If SUSFS fails to patch cleanly on KernelSU-Next, you will see green checks on `Build Kernel (Stock)` and `Build KernelSU-Next`, and a single red X right on `Build KernelSU-Next + SUSFS`.

## Included kernel sources (`config/sources.json`)

| Key | Repo / Branch | Type | Target ROM | Default Toolchain (`auto`) |
|---|---|---|---|---|
| `aospa-shadedark` | `aospa-shadedark/kernel_manifest` (`calcite-xiaomi-sm8450`) | `manifest` | Paranoid Android (Calcite) | `android-r596125` |
| `infinityx` | `aosp-pablo/android_kernel_xiaomi_sm8450` (`17`) | `git` | AOSP / LOS-based | `android-r596125` |
| `lineage` | `LineageOS/android_kernel_xiaomi_sm8450` (`lineage-24.0`) | `git` | Official LineageOS | `android-r596125` |
| `shinkai` | `nekoshirro/platform_kernel_xiaomi_marble` (`17`) | `git` | AOSP / Shinkai Project | `alchemist-llvm-23` |
| `lunaris` | `dhanush281/android_kernel_xiaomi_sm8450` (`5.10.276`) | `git` | Lunaris AOSP | `android-r596125` |
| `evolutionx` | `Evolution-X-Devices/kernel_xiaomi_sm8450` (`cnb-6.6`) | `git` | Evolution X (WIP 6.6) | `android-r596125` |

> **Match your ROM:** Make sure the kernel matches whatever ROM you run on your phone. For example, `melt` and `bouquet` are built for HyperOS, not AOSP.

## Root managers, SUSFS, & NoMount

- **Managers (`config/managers.json`)**:
  - `kernelsu` (`tiann/KernelSU`, `main`)
  - `kernelsu-next` (`pershoot/KernelSU-Next`, `dev-susfs`)
  - `sukisu-nova` (`SukiSU-Nova/SukiSU-Nova`, `main`, or `builtin` when SUSFS is on)
  - `bakasu` (`Baka-SU/BakaSU`, `main`)
- **SUSFS (`config/patch.json`)**: `none`, `latest` (tracks the latest commit on the source's `susfs_branch`, like `gki-android15-6.6` for `evolutionx`, or the default `gki-android12-5.10`), or `stable` (uses the pinned commit per branch in `config/patch.json`).
- **NoMount (`config/patch.json`)**: `none`, `dev`, or `stable` (`v2.3.1`). `shinkai` already has NoMount baked into the kernel tree (`builtin_nomount: true`).

## Speed & cache notes

- **Staying under GitHub's 10 GB cache cap:** `ccache` is limited to `CCACHE_MAXSIZE=2G`. A daily `cleanup.yml` job trims old `ccache` entries while keeping the newest one for each source and leaving the big `toolchain-v1-*` cache alone.
- **Parallel manifest clones:** Repo manifest builds clone sub-projects in parallel (`MANIFEST_FETCH_JOBS=4`) so `Prepare & Fetch` does not crawl.
- **Stick to `lto=thin` for `image-menu`:** Because `image-menu` builds several variants back-to-back in a single job (300-minute limit), `lto=thin` is much less likely to run out of RAM or time out than `lto=full`.
- **Checksum-verified downloads:** Both `LLVM 23.1.7` archives and `HDiffPatch v4.12.2` (`432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a`) are checked against pinned SHA-256 hashes before extraction.
- **Dependabot:** `.github/dependabot.yml` checks `github-actions` weekly so `actions/checkout` and `actions/cache` stay fresh, while kernel, manager, and toolchain versions stay pinned in `config/*.json`.

## Telegram notifications

If you want build summaries (and the ZIP file itself whenever it is 50 MB or smaller) sent straight to a Telegram chat or channel, add these two repo secrets in GitHub:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

Prefer text summaries without uploading the ZIP? Set the repo variable `TELEGRAM_SEND_ZIP=false`.

## Common issues & quick fixes

| What you see in the log | What probably happened & how to fix it |
|---|---|
| `Unable to fetch ... @ ...` | The repo URL, branch, tag, or commit does not exist or has a typo. Double-check `source_ref` or `manager_ref`. |
| `SUSFS ... patch does not apply` | Upstream backports drifted from GKI 5.10 context. Leave `susfs_compat_fixup` enabled (runs `scripts/apply_susfs_compat.py` for `fs/namespace.c`, `fs/stat.c`, and `scripts/kallsyms.c`) or pin a commit in `config/patch.json`. |
| `CONFIG_NOMOUNT=y did not stay enabled` | `olddefconfig` dropped the NoMount option. Check if the NoMount patch actually matches your kernel tree. |
| Runner OOM / killed during `lto=full` | The linker ran out of RAM. Switch to `lto=thin`. |
| `config/devices/marble.conf` (or `.env`) missing | Make sure your device config file is tracked in git and not being ignored by `.gitignore`. |

## Credits

This repo just ties together and automates the work of the developers below. Full credit goes to the original authors:

- **Kernel sources**: [aospa-shadedark](https://github.com/aospa-shadedark) (with [pa-gr](https://github.com/pa-gr) tooling), [dhanush281](https://github.com/dhanush281), [nekoshirro](https://github.com/nekoshirro), [LineageOS](https://github.com/LineageOS), [aosp-pablo](https://github.com/aosp-pablo), [Pzqqt](https://github.com/Pzqqt).
- **Root managers & patches**: [tiann/KernelSU](https://github.com/tiann/KernelSU), [pershoot/KernelSU-Next](https://github.com/pershoot/KernelSU-Next), [SukiSU-Nova](https://github.com/SukiSU-Nova/SukiSU-Nova), [BakaSU](https://github.com/Baka-SU/BakaSU), [simonpunk/susfs4ksu](https://gitlab.com/simonpunk/susfs4ksu), [maxsteeel/nomount](https://github.com/maxsteeel/nomount).
- **Toolchains & packaging**: [Android Clang prebuilts](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86), [LLVM Project](https://github.com/llvm/llvm-project), [osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3), [HDiffPatch](https://github.com/sisong/HDiffPatch).
- **Builder references**: [mohdakil2426/marble-kernel-builder](https://github.com/mohdakil2426/marble-kernel-builder), [bryanyee33/aospa-gki-kernel-build](https://github.com/bryanyee33/aospa-gki-kernel-build), [aosp-pablo/KernelSU-Next-marble](https://github.com/aosp-pablo/KernelSU-Next-marble).
