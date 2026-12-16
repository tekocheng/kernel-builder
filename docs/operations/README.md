# Maintainer Operations, Watchdog & Disaster Recovery Guide

> **Language:** **English** · [Bahasa Indonesia](README.id.md)

This guide covers automated reliability watchdogs, emergency release pull/rollback (`/yank`), Admin 1-tap upstream alerts, and internal draft state backup/restore.

---

## 1. Token Expiry Watchdog

Fine-grained GitHub PATs expire silently unless renewed. Both automation tokens are monitored automatically:

- **`CORE_REPO_TOKEN`** (in `.github/workflows/check-updates.yml` -> `scripts/check_token_expiry.py`):
  - Checked daily at `05:23 UTC` against `CORE_REPO`.
  - Reads GitHub's `github-authentication-token-expiration` response header without ever logging raw token values.
  - Sends an **Admin-only DM** (`TELEGRAM_ADMIN_CHAT_ID`) whenever status is `expiring` (`<= 14` days left), `expired`, or `error`. Never falls back to `TELEGRAM_CHAT_ID`.
- **`GH_TOKEN`** (in Cloudflare Worker `bot/worker.js`):
  - Checked in `/health` (`GH_TOKEN Expiry: ...`).
  - Checked during the `17 */2 * * *` Cloudflare Worker Cron: if `<= 14` days remain (or already expired), notifies `ALLOWED_USER_IDS` via private DM once per UTC day (`02:17 UTC`), and also alerts on Worker Cron dispatch errors.

---

## 2. Emergency Release Pull / Yank (`/yank`)

Use `/yank` when a published kernel release causes regressions or bootloops after publishing/promotion:

### From Telegram Bot
```text
/yank <tag> [reason] [--announce] [dry]
```
- Displays a 2-step confirmation screen (`Tag`, `Mode`, `Channel notice`, and `Reason`).
- Confirming dispatches `.github/workflows/channel-manager.yml` with `action=yank-release`.

### What `yank-release` Does (`scripts/telegram_channel_manager.py`)
1. Reverts the GitHub Release back to **`draft: true`** and prefixes its title with `[YANKED] `, immediately removing it from public GitHub Releases, **Web Kernel Hub**, and **FKM/Horizon `ota.json`** checks.
2. Embeds a `<!-- kb-yanked:... -->` audit marker and prepends a `> **YANKED (...):** <reason>` notice in the release notes.
3. Removes matching slot(s) from `telegram-channel-state` and updates the pinned **Latest Releases Index** message in place (never calls `unpinAllChatMessages`).
4. If `--announce` (`announce_yank=true`) is set, posts one clean zero-emoji `Release Pulled` advisory in `TELEGRAM_CHAT_ID` advising users to flash the previous release or their `/sdcard/<device>-kernel-backup/` ZIP.
5. Protected internal tags (`melt-seed`, `latest`, `telegram-channel-state`, `telegram-news-state`) cannot be yanked.

---

## 3. Admin 1-Tap Upstream Build Alerts (`admin_build_actions`)

When `config/news-feeds.json` (in [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact)) defines `admin_build_actions` on an updated feed (e.g. `aospa-kernel`, `aospa-modules`, `evox-66`, `pixelos-66`, `kernelsu`, `susfs-510`, `susfs-66`, `nomount`):
- The public Telegram channel receives the normal clean news card (zero emojis, zero builder links).
- Your private **`TELEGRAM_ADMIN_CHAT_ID`** receives a concise summary with deduplicated 1-tap inline buttons (`Build AOSPA`, `Build AOSPA LKM`, `Build EvoX`, `Pre-Flight AOSPA`, `Pre-Flight EvoX`, `Pre-Flight PixelOS`, `Check SUSFS Pins`) wired directly to the Telegram Worker callbacks.

---

## 4. Internal State Backup & Restore (`.github/workflows/state-backup.yml`)

Hidden draft state releases (`telegram-news-state` and `telegram-channel-state`) store feed history, muted feeds, and live pinned Telegram message IDs:
- **Weekly Automatic Export**: Runs every Sunday at `02:19 UTC` via `scripts/state_backup.py export` and uploads a canonical SHA-256 verified JSON artifact (`kb-state-backup`, 90-day retention).
- **Manual Backup**: Run `/ops` -> **State Backup**, or **Actions -> State Backup & Restore -> Run workflow (`action=backup`)**.
- **Restore**: Run **Actions -> State Backup & Restore -> Run workflow (`action=restore`)** with the numeric `backup_run_id` holding `kb-state-backup` and `scope` (`all`, `news`, or `channel`; tick `dry_run` to validate checksums first).

---

## 5. Off-Peak Cron Schedule Overview

All scheduled workflows use odd off-peak minutes to avoid top-of-the-hour (`:00`) GitHub queue drops:

| Workflow / Trigger | Schedule (UTC) | Purpose |
| --- | --- | --- |
| Cloudflare Worker Cron (`bot/wrangler.toml`) | `17 */2 * * *` | Primary reliable 2-hourly news feed poll (`scheduled_trigger=true`, 15m dedup guard) |
| `state-backup.yml` | `19 2 * * 0` | Weekly Sunday backup of `telegram-news-state` & `telegram-channel-state` |
| `compat-matrix.yml` | `29 3 * * 1` | Weekly Monday ROM x Manager x SUSFS compatibility matrix |
| `cleanup.yml` | `13 4 * * *` | Daily stale ccache & run housekeeping |
| `check-updates.yml` | `23 5 * * *`, `23 17 * * *` | Twice-daily SUSFS/NoMount/AOSPA LKM/patch monitor + `CORE_REPO_TOKEN` watchdog |
| `auto-build.yml` | `37 6 * * *` | Daily zero-clone Smart Auto-Build check (requires `AUTOBUILD_ENABLED=true`) |
| `weekly-digest.yml` | `41 9 * * 0` | Sunday weekly release & commit summary (requires `WEEKLY_DIGEST_ENABLED=true`) |
| `news-feed.yml` (`telegram-artifact`) | `47 */4 * * *` | Native GitHub Actions off-peak fallback news poll in `tekocheng/telegram-artifact` |
