# AOSPA Marble LKM Builder

[`.github/workflows/build-aospa-lkm.yml`](../../.github/workflows/build-aospa-lkm.yml) builds loadable kernel modules (`.ko`) against stock **Paranoid Android (AOSPA)** kernel trees for Poco F5 / Redmi Note 12 Turbo (`marble` / `marblein`). Use it when you want to keep the stock AOSPA kernel and add:

- `kernelsu.ko` (one of 5 KernelSU variants, or all 5 in parallel).
- `nomount.ko` repacked into a flashable `maxsteeel/nomount` metamodule ZIP (generic GKI `.ko` removed, `updateJson` stripped so managers do not overwrite it, ABI checked against `NM_REQUIRED_VER`).

If you want SUSFS, Droidspaces, custom Kconfig (`ntsync`, `bbr`, `mglru`), or a multi-manager AnyKernel3 menu, run **Build Kernel AOSPA** (`build-aospa.yml`) instead.

## Branches and variants

Config lives in [`config/aospa-lkm.json`](../../config/aospa-lkm.json) and [`lkm/manifest.xml`](../../lkm/manifest.xml).

- `source_branch`: `calcite` (default), `beryl`, or `vauxite`.
- Toolchains: `clang-r596125` for `calcite` and `beryl`, `clang-r510928` for `vauxite`.

| `ksu_variant` | Repository | Default branch | Output |
| --- | --- | --- | --- |
| `KernelSU-Official` (default) | `tiann/KernelSU` | `main` | `kernelsu.ko` bundle (+ optional NoMount ZIP) |
| `KernelSU-Next` | `KernelSU-Next/KernelSU-Next` | `dev` | `kernelsu.ko` bundle (+ optional NoMount ZIP) |
| `SukiSU-Nova` | `SukiSU-Nova/SukiSU-Nova` | `main` | `kernelsu.ko` bundle (+ optional NoMount ZIP) |
| `BakaSU` | `Baka-SU/BakaSU` | `main` | `kernelsu.ko` bundle (+ optional NoMount ZIP) |
| `KOWX712` | `KOWX712/KernelSU` | `master` | `kernelsu.ko` bundle (+ optional NoMount ZIP) |
| `NoMount-only` | None | None | `nomount.ko` + `NoMount-marble-*.zip` (requires `include_nomount=true`) |
| `All` | All 5 above | Per row | Matrix of all 5 variants plus one shared `NoMount-marble-*.zip` |

Do not set `ksu_ref` when `ksu_variant` is `All` or `NoMount-only`.

## Workflow inputs

| Input | Default | Description |
| --- | --- | --- |
| `source_branch` | `calcite` | AOSPA branch (`calcite`, `beryl`, or `vauxite`). |
| `ksu_variant` | `KernelSU-Official` | Variant from the table above. |
| `include_nomount` | `true` | Build `nomount.ko` (`CONFIG_NOMOUNT=m`) and repack a NoMount metamodule ZIP. |
| `kernel_ref` | `""` | Kernel commit SHA, or a full AOSPA `uname -r` triple like `5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3` to pin kernel, modules, and devicetrees. |
| `ksu_ref` | `""` | Optional KernelSU commit, tag, or branch. |
| `nomount_ref` | `""` | Optional NoMount commit, tag, or branch (blank uses latest `maxsteeel/nomount`). |
| `ccache` | `true` | Cache up to 4 GB of `ccache` across runs. |
| `debug_mode` | `false` | Upload `build-output.log`, `out/.config`, and `build-info.txt` on success too. |
| `draft_release` | `false` | Create a draft release and keep it out of the public Telegram channel. |

## Running a build

In GitHub UI, open **Actions -> Build AOSPA LKM -> Run workflow**, choose `source_branch` and `ksu_variant`, and paste your phone's `uname -r` into `kernel_ref` if you are on an older ROM build.

With GitHub CLI:
```bash
gh workflow run build-aospa-lkm.yml -R tekocheng/kernel-builder \
  -f source_branch=calcite \
  -f ksu_variant=KernelSU-Official \
  -f include_nomount=true \
  -f kernel_ref=5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3
```

With Telegram Bot:
- `/lkm ksu branch=calcite nomount=true ref=5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3` (shortcuts: `ksu`, `ksu-next`, `sukisu`, `bakasu`, `kowx`, `nomount-only`, `all`; add `draft` for a draft release).
- `/build` -> **AOSPA LKM** for buttons.
- `/compat <uname -r>` checks existing releases first and offers a build button if nothing matches.

## Outputs and install steps

Each run publishes tag `lkm-<branch>-r<run_number>` with `kernelsu-lkm-<variant>-<branch>[-<ksu_tag>].zip` (contains `kernelsu.ko`, `build-info.txt`, `resolved-manifest.xml`, and `nomount.ko` if enabled), `NoMount-marble-*.zip`, and `SHA256SUMS.txt`.

`kernelsu-lkm-*.zip` is not an AnyKernel3 ZIP. Do not flash it in recovery.

To install KernelSU LKM:
1. Extract `kernelsu.ko` from `kernelsu-lkm-<variant>-<branch>[-<ksu_tag>].zip`.
2. Patch your ROM's stock `init_boot.img` with the matching KernelSU Manager app or `ksud boot-patch -b init_boot.img -m kernelsu.ko`.
3. Flash it:
   ```bash
   fastboot flash init_boot patched_init_boot.img
   fastboot reboot
   ```

To install NoMount, open KernelSU Manager -> **Modules -> Install**, pick `NoMount-marble-*.zip`, and reboot.

## Verification checks

`scripts/aospa_lkm.sh` and `scripts/lkm_repack_nomount.py` (in `kernel-builder-core`) check the revision triple checkout, verify `CONFIG_KSU=m` / `CONFIG_NOMOUNT=m` and the `\x7fELF` header on each `.ko`, abort if `kernelsu.ko` and `nomount.ko` disagree on `vermagic`, and validate `NM_REQUIRED_VER` plus the repacked ZIP layout. [`.github/workflows/auto-retry.yml`](../../.github/workflows/auto-retry.yml) retries transient runner drops or 5xx errors once.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `Exec format error` or module fails to load | `vermagic` does not match your running kernel. Pass your full `uname -r` in `kernel_ref`, or run `/compat <uname>` in Telegram. |
| `ksu_ref cannot be used when ksu_variant is All / NoMount-only` | Clear `ksu_ref`, or pick one KernelSU variant. |
| `include_nomount must be true when ksu_variant is NoMount-only` | Keep `include_nomount=true` for `NoMount-only`. |
| `NoMount` ABI check fails (`NM_REQUIRED_VER`) | Upstream template and driver drifted. Pin a matching tag in `nomount_ref`, or rerun with `debug_mode=true` to inspect `build-output.log`. |
| Recovery rejects `kernelsu-lkm-*.zip` | It is a module bundle, not an AnyKernel3 ZIP. Extract `kernelsu.ko` and patch `init_boot.img`. |
