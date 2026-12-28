# Smart Auto-Build

[`.github/workflows/auto-build.yml`](../../.github/workflows/auto-build.yml) runs daily via `scripts/check_autobuild.py` (in `kernel-builder-core`). It uses `git ls-remote` without cloning kernel trees: when nothing changed it exits in about 15 seconds, and when upstream or your variables changed it builds only the affected source, publishes the AnyKernel3 ZIP with `ota.json` and SLSA provenance, and posts to Telegram.

Scheduled runs stay off by default so they do not spend Actions minutes before you configure them.

## Setup

1. Open **Settings -> Secrets and variables -> Actions -> Variables** in GitHub.
2. Add the two required variables:
   - `AUTOBUILD_ENABLED`: `true` (enables the daily `06:37 UTC` / `13:37 WIB` / `14:37 WITA` schedule).
   - `AUTOBUILD_SOURCES`: comma-separated source keys to track, for example `aospa-shadedark,evolutionx` (max 2 concurrent jobs).
3. Add any optional variables from the table below.
4. Confirm **Settings -> Actions -> General -> Workflow permissions** is set to **Read and write permissions**.
5. Test manually under **Actions -> Smart Auto-Build -> Run workflow**, or with GitHub CLI:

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

## Optional variables

| Variable | Default | Allowed values / examples | Notes |
| --- | --- | --- | --- |
| `AUTOBUILD_SOURCE` | `evolutionx` | Single key from `config/sources.json` | Fallback used only when `AUTOBUILD_SOURCES` is unset. |
| `AUTOBUILD_MANAGER` | `kernelsu-next` | `kernelsu`, `kernelsu-next`, `sukisu-nova`, `bakasu`, `breksu` | Root manager to integrate. |
| `AUTOBUILD_SUSFS` | `stable` | `none`, `latest`, `stable` | `stable` pins official KernelSU automatically. |
| `AUTOBUILD_NOMOUNT` | `none` | `none`, `stable`, `dev` | Optional NoMount patch channel. |
| `AUTOBUILD_DROIDSPACES` | `false` | `true`, `false` | Apply Droidspaces container patches and Kconfig. |
| `AUTOBUILD_EXTRA_KCONFIG` | `""` | `ntsync, mglru`, `winlator`, `gaming`, `bbr`, `CONFIG_FOO=y` | Presets, bundles, or raw `CONFIG_*` entries from `config/kconfig-presets.json`. |
| `AUTOBUILD_LTO` | `thin` | `thin`, `none`, `full` | `thin` fits 16 GB hosted runners best. |
| `AUTOBUILD_UNAME_HASH` | `true` | `true`, `false` | `false` drops commit hashes and `-ab<run_id>` from `uname`. |
| `AUTOBUILD_POST_BOOT_TWEAKS` | `false` | `true`, `false` | Include the AnyKernel3 Vol+/Vol- post-boot tweaks prompt (`MGLRU`, `TCP BBR`, `ZRAM`). |
| `AUTOBUILD_PUBLISH` | `false` | `true`, `false` | `true` publishes releases publicly; `false` creates drafts. |

Example daily setup: `AUTOBUILD_ENABLED=true`, `AUTOBUILD_SOURCES=aospa-shadedark,evolutionx`, `AUTOBUILD_MANAGER=kernelsu-next`, `AUTOBUILD_SUSFS=stable`, `AUTOBUILD_NOMOUNT=stable`, `AUTOBUILD_DROIDSPACES=true`, `AUTOBUILD_EXTRA_KCONFIG=ntsync, mglru`, `AUTOBUILD_LTO=thin`, `AUTOBUILD_UNAME_HASH=true`, `AUTOBUILD_PUBLISH=true`.

## How deduplication works

`scripts/check_autobuild.py` hashes a 16-character SHA-256 fingerprint from the kernel commit (plus manifest commit for manifest trees), manager key and commit, SUSFS channel and commit, NoMount channel and commit when enabled, and the option flags (`droidspaces`, `extra_kconfig`, `uname_hash`, `lto`, `post_boot_tweaks`). It stores that fingerprint in each release body as `<!-- autobuild-fingerprint:... -->` and compares it against the newest `autobuild-<device>-<source>-r*` release:

- Same fingerprint: skips the build (`SKIP`).
- Different fingerprint: queues the source (`BUILD`).
- Upstream lookup error or timeout: marks the source `unresolved:*` and skips it instead of triggering a broken build.

## Companion settings

- Set `TELEGRAM_ADMIN_CHAT_ID` (Secret or Variable) so start, failure, and cancellation alerts go to you privately while public release ZIPs go to `TELEGRAM_CHAT_ID`. Set `TELEGRAM_ADMIN_NOTIFY_SUCCESS=false` to mute completion DMs.
- Run [`clean-releases.yml`](../../.github/workflows/clean-releases.yml) (or `/ops` in Telegram) to prune old releases and tags while keeping `melt-seed`, `latest`, and drafts.
- Change the schedule in [`.github/workflows/auto-build.yml`](../../.github/workflows/auto-build.yml) (default `37 6 * * *`).
- For ad-hoc Telegram builds, see the Cloudflare Worker bot guide in [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact/blob/main/bot/README.md).

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| Scheduled run skips all jobs | `AUTOBUILD_ENABLED` is not set to lowercase `true` under Variables. |
| Job prints `SKIP (up to date)` | Upstream commits and `AUTOBUILD_*` variables match the newest `autobuild-*` release. Trigger manually with `force_build=true`. |
| Job skips with `unresolved upstream ref` | Remote Git host timed out or returned 404. Other healthy sources still build. |
| Release stays a draft | `AUTOBUILD_PUBLISH` defaults to `false`. Set it to `true` in Variables to publish publicly. |
