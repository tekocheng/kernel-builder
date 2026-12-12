# AOSPA Marble LKM Builder Guide

> **English** · [Bahasa Indonesia](README.id.md)

**Build AOSPA LKM** ([`.github/workflows/build-aospa-lkm.yml`](../../.github/workflows/build-aospa-lkm.yml)) is a standalone workflow dedicated exclusively to **Paranoid Android (AOSPA)** on **Poco F5 / Redmi Note 12 Turbo (`marble` / `marblein`)**.

Instead of compiling and flashing a full custom kernel (`Image` + AnyKernel3), it compiles **vermagic-matched loadable kernel modules (`.ko`)** against the exact stock AOSPA kernel tree so you can stay on the stock AOSPA kernel while adding:

- **`kernelsu.ko`** — KernelSU LKM root module (5 supported upstream variants or all in parallel).
- **`nomount.ko` + flashable NoMount metamodule ZIP** — repacked from the upstream `maxsteeel/nomount` release with your marble-specific `nomount.ko` (generic GKI `.ko` removed, `updateJson` stripped so managers do not overwrite it, driver ABI checked against `NM_REQUIRED_VER`).

---

## When to Use AOSPA LKM vs Full Kernel Build

| Need | Recommended Workflow | Notes |
| --- | --- | --- |
| Keep stock AOSPA kernel, only add KernelSU LKM and/or NoMount | **Build AOSPA LKM** (`build-aospa-lkm.yml`) | Fastest turnaround; zero kernel replacement; matches stock `uname -r` vermagic. |
| Want SUSFS, custom Kconfig (`ntsync`, `bbr`, `mglru`), Droidspaces, or multi-manager AK3 menu | **Build Kernel AOSPA** (`build-aospa.yml`) | Compiles a full kernel image packaged as AnyKernel3 ZIP (+ optional GKI v4 `boot.img`). |

---

## Supported Branches & Variants

Configuration lives in [`config/aospa-lkm.json`](../../config/aospa-lkm.json) and [`lkm/manifest.xml`](../../lkm/manifest.xml).

### AOSPA Branches (`source_branch`)
- `calcite` *(default)*
- `beryl`
- `vauxite`

Toolchain is pinned to Google Android Clang **`clang-r596125`** (cached across runs) with optional 4 GB `ccache`.

### KernelSU Variants (`ksu_variant`)

| Variant | Upstream Repository | Default Branch | Output |
| --- | --- | --- | --- |
| `KernelSU-Official` *(default)* | `tiann/KernelSU` | `main` | `kernelsu.ko` bundle (+ optional NoMount ZIP) |
| `KernelSU-Next` | `KernelSU-Next/KernelSU-Next` | `dev` | `kernelsu.ko` bundle (+ optional NoMount ZIP) |
| `SukiSU-Nova` | `SukiSU-Nova/SukiSU-Nova` | `main` | `kernelsu.ko` bundle (+ optional NoMount ZIP) |
| `BakaSU` | `Baka-SU/BakaSU` | `main` | `kernelsu.ko` bundle (+ optional NoMount ZIP) |
| `KOWX712` | `KOWX712/KernelSU` | `master` | `kernelsu.ko` bundle (+ optional NoMount ZIP) |
| `NoMount-only` | *(none)* | — | Only `nomount.ko` + flashable `NoMount-marble-*.zip` (requires `include_nomount=true`) |
| `All` | All 5 variants above | — | Runs a parallel matrix for all 5 KernelSU variants; attaches one shared `NoMount-marble-*.zip` |

> **Constraint:** `ksu_ref` cannot be set when `ksu_variant` is `All` or `NoMount-only`. `include_nomount` must remain `true` when `ksu_variant` is `NoMount-only`.

---

## Workflow Inputs

| Input | Default | Description |
| --- | --- | --- |
| `source_branch` | `calcite` | AOSPA Marble kernel/modules/devicetrees branch (`calcite`, `beryl`, `vauxite`). |
| `ksu_variant` | `KernelSU-Official` | One of the 5 KernelSU variants, `NoMount-only`, or `All`. |
| `include_nomount` | `true` | Also compile `nomount.ko` (`CONFIG_NOMOUNT=m`) and repack a flashable NoMount metamodule ZIP. |
| `kernel_ref` | `""` | Optional pin for exact vermagic matching. Accepts either a single kernel commit SHA **or** a full AOSPA `uname -r` triple such as `5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3` (automatically checks out matching kernel, `-modules`, and `-devicetrees` SHAs). |
| `ksu_ref` | `""` | Optional KernelSU commit, tag, or branch override (blank = variant default). |
| `nomount_ref` | `""` | Optional NoMount commit, tag, or branch override (blank = latest upstream `maxsteeel/nomount`). |
| `ccache` | `true` | Persist 4 GB `ccache` across runs to accelerate rebuilds. |
| `debug_mode` | `false` | Upload `build-output.log`, `out/.config`, and `build-info.txt` even on success. |
| `draft_release` | `false` | Create the GitHub Release as a draft (and hold public Telegram channel delivery). |

---

## How to Run

### Option 1 — GitHub Actions UI
1. Open **Actions** → **Build AOSPA LKM** → **Run workflow**.
2. Pick `source_branch` and `ksu_variant`.
3. *(Recommended when your phone is on an older AOSPA build)* Paste your phone's `uname -r` output into `kernel_ref` so the compiled module matches your running kernel vermagic verbatim.
4. Click **Run workflow**.

### Option 2 — GitHub CLI (`gh`)
```bash
gh workflow run build-aospa-lkm.yml -R tekocheng/kernel-builder \
  -f source_branch=calcite \
  -f ksu_variant=KernelSU-Official \
  -f include_nomount=true \
  -f kernel_ref=5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3
```

### Option 3 — Telegram Bot
- **Direct command:**
  ```text
  /lkm ksu branch=calcite nomount=true ref=5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3
  ```
  Supported shortcuts: `ksu`, `ksu-next`, `sukisu`, `bakasu`, `kowx`, `nomount-only`, `all`. Add `draft` to create a draft release.
- **Interactive menu:** send `/build` and tap **AOSPA LKM**.
- **Auto-match from `uname -r`:** send `/compat <paste your uname -r>` — the bot checks existing releases for a vermagic match and provides a 1-tap button to dispatch a matching **Build AOSPA LKM** run if none exists yet.

---

## Release Outputs & Installation

Successful runs publish a GitHub Release tagged `lkm-<branch>-r<run_number>` (also filterable under **AOSPA LKM** in the Web Kernel Hub) with:

- **`kernelsu-lkm-<variant>-<branch>-r<run_number>.zip`** — bundle archive containing `kernelsu.ko`, `build-info.txt` (exact `vermagic`, SHA-256, revisions, manager package/hash), `resolved-manifest.xml`, and `nomount.ko` (when enabled).
- **`NoMount-marble-*.zip`** — ready-to-flash NoMount metamodule ZIP repacked with `lkm/nomount-android12-5.10.ko`.
- **`SHA256SUMS.txt`** — SHA-256 checksums for all assets.

### Installing `kernelsu.ko` (LKM Root)
> `kernelsu-lkm-*.zip` is **not** an AnyKernel3 flashable ZIP.

1. Extract `kernelsu.ko` from `kernelsu-lkm-<variant>-<branch>-r<run_number>.zip`.
2. Obtain the stock `init_boot.img` matching your current AOSPA ROM build.
3. Patch `init_boot.img` using the matching KernelSU Manager app (select custom LKM / `kernelsu.ko`) or `ksud boot-patch -b init_boot.img -m kernelsu.ko`.
4. Flash the patched `init_boot.img` via fastboot:
   ```bash
   fastboot flash init_boot patched_init_boot.img
   fastboot reboot
   ```

### Installing NoMount Metamodule
1. Ensure KernelSU (LKM or GKI) is active on the matching AOSPA kernel.
2. Open KernelSU Manager → **Modules** → **Install** and select **`NoMount-marble-*.zip`**.
3. Reboot.

---

## How Vermagic & Safety Verification Works

Every run performs automated checks via [`scripts/aospa_lkm.sh`](../../scripts/aospa_lkm.sh) and [`scripts/lkm_repack_nomount.py`](../../scripts/lkm_repack_nomount.py):

1. **Revision triple checkout**: if `kernel_ref` contains `<kernel>-m<modules>-d<dt>` (standard AOSPA `uname -r`), all three repositories (`sm8450`, `sm8450-modules`, `sm8450-devicetrees`) are pinned to those exact commits.
2. **ELF & Kconfig verification**: confirms `CONFIG_KSU=m` / `CONFIG_NOMOUNT=m` in `out/.config` and validates the `\x7fELF` magic header on each `.ko`.
3. **Cross-module vermagic guard**: extracts `vermagic` from both `kernelsu.ko` and `nomount.ko` and aborts if they ever diverge.
4. **NoMount ABI & ZIP integrity check**: validates the compiled driver ABI against `NM_REQUIRED_VER` in upstream `customize.sh`, strips `updateJson`, removes unrelated generic GKI `.ko` binaries, and verifies the repacked ZIP archive.
5. **Auto-Retry Watcher**: transient GitHub runner disconnects or 5xx network errors during `Build AOSPA LKM` are automatically retried by [`.github/workflows/auto-retry.yml`](../../.github/workflows/auto-retry.yml).

---

## Troubleshooting

| Symptom | Cause & Fix |
| --- | --- |
| `insmod: failed to load ... Exec format error` / module fails to load on boot | Vermagic mismatch between the `.ko` and your phone's running kernel. Run `uname -r` on your device and pass the full string to `kernel_ref` (or use `/compat <uname>` in the Telegram bot). |
| `Error: ksu_ref cannot be used when ksu_variant is All / NoMount-only` | Clear `ksu_ref` when building `All` or `NoMount-only`, or select a single KernelSU variant. |
| `Error: include_nomount must be true when ksu_variant is NoMount-only` | Keep `include_nomount=true` when using `NoMount-only`. |
| Build fails on `NoMount` ABI check (`NM_REQUIRED_VER`) | Upstream `maxsteeel/nomount` updated its release template ahead of/behind the driver source. Pin a matching tag in `nomount_ref` or enable `debug_mode=true` to inspect `build-output.log`. |
| Flashed `kernelsu-lkm-*.zip` in recovery and it failed | That ZIP is a distribution bundle containing `kernelsu.ko` + metadata, not an AnyKernel3 installer. Extract `kernelsu.ko` and patch `init_boot.img` instead. |
