# Smart Auto-Build Guide

> **English** · [Bahasa Indonesia](README.id.md)

**Smart Auto-Build** ([`.github/workflows/auto-build.yml`](../../.github/workflows/auto-build.yml)) checks upstream kernel, root manager, SUSFS, and NoMount commits daily using lightweight zero-clone `git ls-remote` lookups via [`scripts/check_autobuild.py`](../../scripts/check_autobuild.py).

- **Nothing changed?** Finishes in **~15 seconds** and uses virtually zero GitHub Actions minutes.
- **Upstream updated (or your config changed)?** Automatically builds only the changed source(s), packages AnyKernel3 ZIPs (+ optional GKI v4 `boot.img`), generates `ota.json` and SLSA provenance, creates a GitHub Release (draft or public), and sends the release to Telegram.

---

## Quick Setup (Step by Step)

Scheduled runs are **disabled by default** so Actions minutes are never burned unexpectedly.

### Step 1 — Open GitHub Repository Variables
1. Open your repository on GitHub.
2. Go to **Settings** → **Secrets and variables** → **Actions**.
3. Switch to the **Variables** tab (not *Secrets*).

### Step 2 — Add Required Variables
Click **New repository variable** and add at minimum:

| Variable | Example Value | Purpose |
| --- | --- | --- |
| `AUTOBUILD_ENABLED` | `true` | Enables the daily cron schedule (`06:37 UTC` / `13:37 WIB` / `14:37 WITA`). |
| `AUTOBUILD_SOURCES` | `aospa-shadedark,evolutionx` | Comma-separated list of kernel presets to track & build in parallel (max 2 concurrent jobs). |

### Step 3 — Add Optional Feature Variables
Configure any extra build options you want included automatically:

| Variable | Default | Allowed Values / Examples | Description |
| --- | --- | --- | --- |
| `AUTOBUILD_SOURCES` | *(unset)* | `aospa-shadedark,evolutionx,crdroid,lineage,infinityx,lunaris,pixelos` | Comma-separated preset list (overrides `AUTOBUILD_SOURCE`). |
| `AUTOBUILD_SOURCE` | `evolutionx` | Single preset from `config/sources.json` | Single fallback source used only when `AUTOBUILD_SOURCES` is unset. |
| `AUTOBUILD_MANAGER` | `kernelsu-next` | `kernelsu`, `kernelsu-next`, `sukisu-nova`, `bakasu` | Root manager to integrate. |
| `AUTOBUILD_SUSFS` | `stable` | `none`, `latest`, `stable` | SUSFS channel (`stable` recommended for unattended builds; auto-pins official KernelSU). |
| `AUTOBUILD_NOMOUNT` | `none` | `none`, `stable`, `dev` | Optional NoMount patches. |
| `AUTOBUILD_DROIDSPACES` | `false` | `true`, `false` | Enable Droidspaces container kABI patches + configs. |
| `AUTOBUILD_EXTRA_KCONFIG` | `""` | `ntsync, mglru`, `winlator`, `gaming`, `bbr`, `CONFIG_FOO=y` | Any preset, bundle, or `CONFIG_*` directive from `config/kconfig-presets.json`. |
| `AUTOBUILD_LTO` | `thin` | `thin`, `none`, `full` | LTO mode (`thin` is fastest & safest on 16 GB hosted runners). |
| `AUTOBUILD_UNAME_HASH` | `true` | `true`, `false` | Set `false` for clean unames without commit hashes or `-ab<run_id>` (e.g. `5.10.272-calcite`). |
| `AUTOBUILD_BOOT_IMG` | `false` | `true`, `false` | Also build and attach an opt-in GKI v4 fastboot `boot.img`. |
| `AUTOBUILD_POST_BOOT_TWEAKS` | `false` | `true`, `false` | Bundle the opt-in AnyKernel3 Vol+/Vol- post-boot tweaks prompt (`MGLRU`, `TCP BBR`, `ZRAM`). |
| `AUTOBUILD_PUBLISH` | `false` | `true`, `false` | `true` publishes GitHub Releases immediately (visible on Kernel Hub & OTA); `false` creates Draft releases for review. |

### Step 4 — Verify Workflow Permissions
Go to **Settings** → **Actions** → **General** → **Workflow permissions** and ensure **Read and write permissions** is selected so the release job can create GitHub Releases and tags.

### Step 5 — Run a First Test Manually
1. Open the **Actions** tab → **Smart Auto-Build** → **Run workflow**.
2. Pick a source, manager, and features (tick `force_build` if you want to force a build immediately).
3. Or trigger via GitHub CLI:

```bash
gh workflow run auto-build.yml -R tekocheng/kernel-builder \
  -f kernel_source=aospa-shadedark \
  -f manager=kernelsu \
  -f susfs=stable \
  -f nomount=stable \
  -f droidspaces=true \
  -f 'extra_kconfig=ntsync, mglru' \
  -f lto=thin \
  -f publish_release=true \
  -f force_build=true
```

---

## Example Configurations

### Full-Featured Daily Setup (AOSPA + Evolution X)
- `AUTOBUILD_ENABLED` = `true`
- `AUTOBUILD_SOURCES` = `aospa-shadedark,evolutionx`
- `AUTOBUILD_MANAGER` = `kernelsu-next`
- `AUTOBUILD_SUSFS` = `stable`
- `AUTOBUILD_NOMOUNT` = `stable`
- `AUTOBUILD_DROIDSPACES` = `true`
- `AUTOBUILD_EXTRA_KCONFIG` = `ntsync, mglru`
- `AUTOBUILD_LTO` = `thin`
- `AUTOBUILD_UNAME_HASH` = `true`
- `AUTOBUILD_BOOT_IMG` = `false`
- `AUTOBUILD_PUBLISH` = `true`

### Clean-Uname Minimal Setup (Single ROM)
- `AUTOBUILD_ENABLED` = `true`
- `AUTOBUILD_SOURCES` = `aospa-shadedark`
- `AUTOBUILD_MANAGER` = `kernelsu`
- `AUTOBUILD_SUSFS` = `stable`
- `AUTOBUILD_UNAME_HASH` = `false`
- `AUTOBUILD_PUBLISH` = `false` *(review Draft before publishing)*

---

## How Fingerprint Deduplication Works

On every run, `scripts/check_autobuild.py` computes a 16-char SHA-256 **fingerprint** over:
- Kernel commit SHA (plus manifest commit SHA for manifest sources like `aospa-shadedark`)
- Root manager key & commit SHA
- SUSFS channel & commit SHA
- NoMount channel & commit SHA (when enabled)
- Enabled flags & options (`droidspaces`, `extra_kconfig`, `uname_hash`, `lto`, `build_boot_img`, `post_boot_tweaks`)

That fingerprint is embedded inside each auto-build release body (`<!-- autobuild-fingerprint:... -->`). Before compiling, `check_autobuild.py` compares the live fingerprint against the newest release matching `autobuild-<device>-<source>-r*`:
- **Same fingerprint** → skipped immediately (`SKIP`).
- **Different fingerprint** (upstream commit pushed OR you changed any `AUTOBUILD_*` variable) → queued into the build matrix (`BUILD`).
- **Transient upstream error / timeout** → source is marked `unresolved:*` and safely skipped without triggering a spurious rebuild.

---

## Recommended Companion Settings

- **Keep your Telegram channel clean**: set `TELEGRAM_ADMIN_CHAT_ID` (Secret or Variable) to your personal Telegram user ID so `Build started`, `Build failed`, and `Build cancelled` alerts go to you privately while only `Build succeeded` ZIPs post to `TELEGRAM_CHAT_ID` (you also receive a concise completion DM by default; set `TELEGRAM_ADMIN_NOTIFY_SUCCESS=false` to mute it).
- **Release cleanup**: run [`clean-releases.yml`](../../.github/workflows/clean-releases.yml) (or via Telegram `/ops`) to prune older releases & Git tags while keeping the newest releases per kernel source (automatically protecting `melt-seed`, `latest`, and drafts).
- **Custom schedule time**: edit the cron expression in [`.github/workflows/auto-build.yml`](../../.github/workflows/auto-build.yml) (default `37 6 * * *` = 06:37 UTC daily).

---

## Troubleshooting

| Symptom | Cause & Fix |
| --- | --- |
| Scheduled run finishes immediately with skipped jobs | `AUTOBUILD_ENABLED` is not set to `true` (exact lowercase string) under *Variables*. |
| Check job says `SKIP (up to date)` even though you want a rebuild | Upstream commits and all `AUTOBUILD_*` options match the latest `autobuild-*` release. Run manually with `force_build=true` to rebuild anyway. |
| Source skipped with `unresolved upstream ref` | Remote Git server timed out or returned 404 (e.g. a deleted upstream repo). Smart Auto-Build skips that source safely while still building healthy sources. |
| Release created as Draft instead of Public | `AUTOBUILD_PUBLISH` defaults to `false`. Set `AUTOBUILD_PUBLISH=true` in Variables to publish automatically. |
| Want to trigger ad-hoc builds from Telegram | See the stateless Cloudflare Workers bot guide in [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact/blob/main/bot/README.md). |
