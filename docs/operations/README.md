# Maintainer Operations and Recovery

This guide covers token expiry alerts, emergency release pulls (`/yank`), admin build buttons on news alerts, internal state backups, and the cron schedule.

## Token expiry watchdog

- `CORE_REPO_TOKEN`: `check-updates.yml` runs `scripts/check_token_expiry.py` daily at `05:23 UTC` against `CORE_REPO` and reads GitHub's `github-authentication-token-expiration` header without logging the token. It sends a DM to `TELEGRAM_ADMIN_CHAT_ID` when status is `expiring` (`<= 14` days left), `expired`, or `error`, and never falls back to `TELEGRAM_CHAT_ID`.
- `GH_TOKEN`: the Cloudflare Worker in `tekocheng/telegram-artifact` (`bot/worker.js`) shows expiry status in `/health` and sends one DM per UTC day (`02:17 UTC`) to `ALLOWED_USER_IDS` when 14 days or fewer remain, or when the Worker cron fails to dispatch.

## Emergency release pull (`/yank`)

Use `/yank` when a published build causes bootloops or regressions:

```text
/yank <tag> [reason] [--announce] [dry]
```

After you confirm in Telegram, the bot dispatches `.github/workflows/channel-manager.yml` with `action=yank-release`. `scripts/telegram_channel_manager.py` then:
1. Sets the release back to `draft: true` and prefixes the title with `[YANKED] `, removing it from public GitHub Releases, the Web Kernel Hub, and `ota.json`.
2. Writes a `<!-- kb-yanked:... -->` marker and prepends a `> YANKED (...): <reason>` note to the release body.
3. Drops the matching slot from `telegram-channel-state` and updates the pinned releases index in place (it never calls `unpinAllChatMessages`).
4. Posts one `Release Pulled` notice to `TELEGRAM_CHAT_ID` when `--announce` (`announce_yank=true`) is set.

Protected tags (`melt-seed`, `latest`, `telegram-channel-state`, `telegram-news-state`) cannot be yanked.

## Admin build buttons on news alerts

When a feed in `tekocheng/telegram-artifact/config/news-feeds.json` sets `admin_build_actions` (currently `kernelsu`, `nomount`, `susfs-510`, `susfs-66`, `aospa-kernel`, `aospa-modules`, `evox-66`, `pixelos-66`, `bianca-66`), the public channel still gets only the regular news post without builder links. `TELEGRAM_ADMIN_CHAT_ID` receives a separate summary with inline buttons mapped from `ADMIN_BUILD_ACTION_BUTTONS` (`Build AOSPA`, `Build AOSPA LKM`, `Build EvoX`, `Pre-Flight AOSPA`, `Pre-Flight EvoX`, `Pre-Flight PixelOS`, `Pre-Flight Bianca`, `Check SUSFS Pins`).

## State backup and restore

Hidden draft releases `telegram-news-state` and `telegram-channel-state` store feed history, muted feeds, and pinned message IDs.

- Scheduled export: `.github/workflows/state-backup.yml` runs every Sunday at `02:19 UTC` (`scripts/state_backup.py export`) and uploads artifact `kb-state-backup` (SHA-256 verified, 90-day retention). `telegram-artifact` runs its own backup every Sunday at `02:23 UTC`.
- Manual export: run `/ops` -> **State Backup**, or **Actions -> State Backup & Restore -> Run workflow (`action=backup`)**.
- Restore: run **Actions -> State Backup & Restore -> Run workflow (`action=restore`)** with the numeric `backup_run_id` and `scope` (`all`, `news`, or `channel`). Tick `dry_run` to check checksums without writing.

## Cron schedule

Workflows run on odd minutes so they avoid top-of-the-hour (`:00`) GitHub queue spikes:

| Trigger | Repo | Schedule (UTC) | Purpose |
| --- | --- | --- | --- |
| Worker cron (`bot/wrangler.toml`) | `telegram-artifact` | `17 */2 * * *` | Primary news poll (`scheduled_trigger=true`, 15 min dedup) |
| `state-backup.yml` | `kernel-builder` | `19 2 * * 0` | Weekly backup of `telegram-channel-state` |
| `state-backup.yml` | `telegram-artifact` | `23 2 * * 0` | Weekly backup of `telegram-news-state` and license store |
| `compat-matrix.yml` | `kernel-builder` | `29 3 * * 1` | Weekly ROM x Manager x SUSFS matrix |
| `cleanup.yml` | `kernel-builder` | `13 4 * * *` | Daily stale ccache and run cleanup |
| `check-updates.yml` | `kernel-builder` | `23 5 * * *`, `23 17 * * *` | SUSFS/NoMount/AOSPA LKM monitor and `CORE_REPO_TOKEN` check |
| `auto-build.yml` | `kernel-builder` | `37 6 * * *` | Daily Smart Auto-Build check (needs `AUTOBUILD_ENABLED=true`) |
| `weekly-digest.yml` | `kernel-builder` | `41 9 * * 0` | Sunday digest (needs `WEEKLY_DIGEST_ENABLED=true`) |
| `news-feed.yml` | `telegram-artifact` | `47 */4 * * *` | Backup GitHub Actions news poll |
