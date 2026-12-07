# Android Kernel Builder (Poco F5 / Redmi Note 12 Turbo)

GitHub Actions workflow for building **Poco F5 / Redmi Note 12 Turbo** (`marble` / `marblein`) kernels and packing them straight into flashable **AnyKernel3** ZIPs.

All kernel sources, root managers, toolchains, and device settings live in `config/`. Just pick what you want in the **Actions** tab and the script plans and builds the requested variants for you.

> **Quick note:** The default setup is tuned for `marble`. To add another device, drop a `config/devices/<name>.env` file, add it to the workflow dropdowns, and double-check the AnyKernel3 properties.

## What you get

- Builds the `Image` target (auto-detecting `Image`, `Image.gz`, or `Image.gz-dtb`).
- Packs a flashable **AnyKernel3** ZIP with `marble` / `marblein` device checks targeting **`boot`** (and backs up your current boot image first).
- Runs on free GitHub-hosted `ubuntu-24.04` runners—no local build server required.
- In the default **`image-menu`** mode, all selected manager variants are packed into **one ZIP** (pick with Volume+ / Volume- during flash). In **`image-only`** or **`full`** mode, each combination gets its own ZIP.
- Generates `build-manifest.json`, `build-info.txt`, and `project-commits.tsv` so you can always trace the exact kernel, manager, SUSFS, NoMount, and toolchain revisions used.

## How to run on GitHub Actions

1. Fork or push this repo to GitHub.
2. Open the **Actions** tab:
   - **Build Kernel**: quick menu for building a single manager (`image-only`).
   - **Build Kernel Advanced**: full menu—select multiple managers at once (`image-menu`), override `source_ref` / `manager_ref`, toggle `ccache`, run `build_scope=full`, and more.
   - **Build Kernel Custom**: build directly from your own manifest or kernel git URL (`owner/repo#branch`).
3. Pick your options and click **Run workflow**.
4. Once it wraps up, grab the ZIP from **Artifacts** (kept for 14 days) or check **Telegram** if you configured a bot token.

## Split build stages (easy error tracking)

Instead of hiding everything inside one giant `Build` step, the workflow splits the run into clear stages in the GitHub Actions UI:

### For `image-only` or `full`
1. **Prepare & Fetch Sources** — resolve `plan.env`, install dependencies once, clone sources (in parallel for manifests), and set up the toolchain + `PATH`.
2. **Patch NoMount** *(skipped if `nomount=none`)* — run the NoMount setup script and enable `CONFIG_NOMOUNT=y`.
3. **Patch SUSFS** *(skipped if `susfs=none`)* — fetch `susfs4ksu` and apply manager/kernel SUSFS patches.
4. **Build Kernel & Package** — compile the kernel (plus modules/DTBs in `full`), pack AnyKernel3, and write build metadata.

### For `image-menu` (Advanced & Custom)
1. **Prepare & Fetch Sources** — clone the tree, set up the toolchain, and fetch `hdiffz`/`hpatchz`.
2. **Patch NoMount** *(skipped if `nomount=none`)* — applied before the stock build so every variant inherits it.
3. **Build Kernel (Stock)** — compile a clean stock `Image` (`CONFIG_KSU=n`) as the diff baseline.
4. **Per-Manager Builds** *(only runs for the managers you checked)*:
   - **Build KernelSU** & **Build KernelSU + SUSFS**
   - **Build KernelSU-Next** & **Build KernelSU-Next + SUSFS**
   - **Build SukiSU Nova** & **Build SukiSU Nova + SUSFS**
   - **Build BakaSU** & **Build BakaSU + SUSFS**
5. **Package AnyKernel3 Menu ZIP & Metadata** — bundle the stock `Image` + binary diffs (`bs_patches/*.p`) into one menu ZIP.

So if SUSFS conflicts on KernelSU-Next, you'll see green checks on `Build Kernel (Stock)` and `Build KernelSU-Next`, and a clear red X right on `Build KernelSU-Next + SUSFS`.

## Included kernel sources (`config/sources.json`)

| Key | Repo / Branch | Type | Target ROM | Default Toolchain (`auto`) |
|---|---|---|---|---|
| `aospa-shadedark` | `aospa-shadedark/kernel_manifest` (`calcite-xiaomi-sm8450`) | `manifest` | Paranoid Android (Calcite) | `android-r596125` |
| `infinityx` | `aosp-pablo/android_kernel_xiaomi_sm8450` (`17`) | `git` | AOSP / LOS-based | `llvm-23.1.7` |
| `lineage` | `LineageOS/android_kernel_xiaomi_sm8450` (`lineage-24.0`) | `git` | Official LineageOS | `llvm-23.1.7` |
| `shinkai` | `nekoshirro/platform_kernel_xiaomi_marble` (`17`) | `git` | AOSP / Shinkai Project | `llvm-23.1.7` |
| `lunaris` | `dhanush281/android_kernel_xiaomi_sm8450` (`5.10.276`) | `git` | Lunaris AOSP | `llvm-23.1.7` |
| `melt` | `Pzqqt/android_kernel_xiaomi_marble` (`melt-rebase`) | `git` | HyperOS | `llvm-23.1.7` |
| `bouquet` | `Pzqqt/android_kernel_xiaomi_marble` (`bouquet_ci`) | `git` | AOSP / LOS-based | `llvm-slim-23.1.7` |

> **Heads up:** Match the kernel source with the ROM on your phone (e.g., `melt` is specifically for HyperOS).

## Root managers, SUSFS, & NoMount

- **Managers (`config/managers.json`)**:
  - `kernelsu` (`tiann/KernelSU`, `main`)
  - `kernelsu-next` (`pershoot/KernelSU-Next`, `dev-susfs`)
  - `sukisu-nova` (`SukiSU-Nova/SukiSU-Nova`, `main` / `builtin` when SUSFS is enabled)
  - `bakasu` (`Baka-SU/BakaSU`, `main`)
- **SUSFS (`config/patch.json`)**: `none`, `latest` (tip of the device's `gki-android12-5.10` branch), or `stable` (pinned commit).
- **NoMount (`config/patch.json`)**: `none`, `dev`, or `stable` (`v2.3.1`). For `shinkai`, NoMount is already baked into the tree (`builtin_nomount: true`).

## Speed & cache optimizations

- **Keep under GitHub's 10 GB cache limit:** `ccache` is split out from `thinlto` and capped (`CCACHE_MAXSIZE=2G`). `cleanup.yml` runs on a schedule to prune stale `ccache` entries while keeping the latest one per source and protecting the large `toolchain-v1-*` cache from eviction.
- **Parallel manifest clones:** When building a `manifest` source, sub-projects are cloned in parallel (`MANIFEST_FETCH_JOBS=4`) to cut down `Prepare & Fetch` time.
- **Prefer `lto=thin` for `image-menu`:** Since `image-menu` compiles multiple variants sequentially in one job (300-minute cap), `lto=thin` is much safer on runner RAM and time limits than `lto=full`.
- **Dependabot (optional):** Enable `.github/dependabot.yml` strictly for `github-actions` so `actions/checkout` / `actions/cache` stay updated weekly, while kernel, manager, and toolchain pins remain manually controlled in `config/*.json`.

## Telegram notifications

To send build summaries (and the ZIP itself when <= 50 MB) straight to a Telegram chat or channel, add these repository secrets in GitHub:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

If you only want text summaries without uploading the ZIP, set the repository variable `TELEGRAM_SEND_ZIP=false`.

## Local Web Workbench

This repo also includes the **Android Kernel Builder Workbench** web app to preview `plan.env`, inspect the Actions matrix, check split **Pipeline Steps**, parse XML manifests, render `anykernel.sh`, validate configs, and export the optimization bundle (`.github/workflows/build-advanced.yml`, `cleanup.yml`, `dependabot.yml`, `config/devices/*.env`):

```bash
npm install
npm run dev
```

Open `http://localhost:3000` in your browser.

## Quick troubleshooting

| What showed up in the log | Likely cause & fix |
|---|---|
| `Unable to fetch ... @ ...` | Repo URL, branch, tag, or commit is wrong or missing. Check `source_ref` or `manager_ref`. |
| `SUSFS ... patch does not apply` | Kernel/manager version doesn't match the chosen SUSFS branch. Pin a compatible commit in `config/patch.json`. |
| `CONFIG_NOMOUNT=y did not stay enabled` | NoMount Kconfig option got dropped during `olddefconfig`. Check patch compatibility with your kernel tree. |
| Runner OOM / killed during `lto=full` | Ran out of memory while linking. Switch to `lto=thin`. |
| `config/devices/marble.env` missing | Make sure your device env file is committed in git and not ignored by `.gitignore`. |

## Credits

This project just wires together and automates the hard work of the developers below—full credit goes to the original authors:

- **Kernel sources**: [aospa-shadedark](https://github.com/aospa-shadedark) (with [pa-gr](https://github.com/pa-gr) tooling), [dhanush281](https://github.com/dhanush281), [nekoshirro](https://github.com/nekoshirro), [LineageOS](https://github.com/LineageOS), [aosp-pablo](https://github.com/aosp-pablo), [Pzqqt](https://github.com/Pzqqt).
- **Root managers & patches**: [tiann/KernelSU](https://github.com/tiann/KernelSU), [pershoot/KernelSU-Next](https://github.com/pershoot/KernelSU-Next), [SukiSU-Nova](https://github.com/SukiSU-Nova/SukiSU-Nova), [BakaSU](https://github.com/Baka-SU/BakaSU), [simonpunk/susfs4ksu](https://gitlab.com/simonpunk/susfs4ksu), [maxsteeel/nomount](https://github.com/maxsteeel/nomount).
- **Toolchains & packaging**: [Android Clang prebuilts](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86), [LLVM Project](https://github.com/llvm/llvm-project), [osm0sis/AnyKernel3](https://github.com/osm0sis/AnyKernel3), [HDiffPatch](https://github.com/sisong/HDiffPatch).
- **Builder references**: [mohdakil2426/marble-kernel-builder](https://github.com/mohdakil2426/marble-kernel-builder), [bryanyee33/aospa-gki-kernel-build](https://github.com/bryanyee33/aospa-gki-kernel-build), [aosp-pablo/KernelSU-Next-marble](https://github.com/aosp-pablo/KernelSU-Next-marble).
