# Telegram Build Bot (Cloudflare Workers)

> 🌐 **Language:** **English** | [Bahasa Indonesia](README.id.md)

Trigger kernel builds (`AOSPA`, `AOSP`, `Melt`, `Bouquet`), inspect `/latest` releases, `/rebuild` older releases, run `/dryrun` matrix checks, check live `/status`, view `/id`, and `/cancel` active runs directly from Telegram — **free 24/7**, no VPS, no credit card, and no KV/database required (fully stateless).

---

## Step-by-Step Setup (Works Directly from a Phone Browser)

### Step 1 — Find Your Telegram User ID
To ensure strangers cannot trigger builds on your repository, the bot only responds to numeric User IDs listed in `ALLOWED_USER_IDS`.
1. Open Telegram and message `@userinfobot` (or `@RawDataBot`).
2. Copy your numeric **Id** (e.g. `123456789`).

### Step 2 — Create a GitHub Fine-Grained PAT (Actions-Only Token)
1. Open: https://github.com/settings/personal-access-tokens/new
2. **Token name**: `kernel-builder-tg-bot`
3. **Expiration**: choose your preferred lifetime (e.g. 90 days or 1 year).
4. **Repository access**: select **Only select repositories** → pick `tekocheng/kernel-builder`.
5. **Permissions → Repository permissions**:
   - **Actions** → set to **Read and write** *(required to dispatch, monitor, and cancel workflows)*.
   - **Contents** → set to **Read-only** *(optional for public repos — `/latest` falls back anonymously; required for `/latest` on private repos)*.
6. Click **Generate token** and copy the token starting with `github_pat_...`.

### Step 3 — Deploy the Worker on Cloudflare (Free Tier)
1. Sign in or create a free account at https://dash.cloudflare.com
2. In the sidebar, open **Compute (Workers) → Workers & Pages**.
3. Click **Create** → choose **Start with Hello World!**.
4. Name your worker (e.g. `kernel-builder-bot`) and click **Deploy**.
5. Click **Edit code**.
6. Delete all starter code, then **copy-paste the entire contents of `bot/worker.js`** from this repository.
7. Click **Deploy** (top-right).
8. Open your Worker URL (`https://kernel-builder-bot.<your-subdomain>.workers.dev`) in a browser — it should display:
   `kernel-builder telegram bot ok`

### Step 4 — Add Secrets & Variables in Cloudflare
1. Go back to your worker (`kernel-builder-bot`) → **Settings** → **Variables and Secrets** → **+ Add**.
2. Add these **5 entries**:

| Name | Type | Value |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | **Secret** | Bot token from `@BotFather` (can reuse your existing notification bot) |
| `TELEGRAM_WEBHOOK_SECRET` | **Secret** | Any random secret string you choose, e.g. `kb_secret_98421xYz` (letters, digits, `_`, `-`) |
| `ALLOWED_USER_IDS` | **Secret** | Your Telegram User ID from Step 1 (comma-separated for multiple admins) |
| `GH_TOKEN` | **Secret** | The `github_pat_...` token from Step 2 |
| `GH_REPO` | **Text** | `tekocheng/kernel-builder` |

3. Click **Deploy / Save**.

### Step 5 — Register the Telegram Webhook (`setWebhook`)
Run this single `curl` command (replace the 3 placeholders with your values):

```bash
curl -sS -X POST "https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/setWebhook" \
  -d "url=https://kernel-builder-bot.<your-subdomain>.workers.dev" \
  -d "secret_token=<TELEGRAM_WEBHOOK_SECRET>"
```

Expected response:
```json
{"ok":true,"result":true,"description":"Webhook was set"}
```

*(Optional)* Verify webhook status at any time:
```bash
curl -sS "https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/getWebhookInfo"
```

### Step 6 — Test in Telegram
Open a chat with your bot and try:
- `/build` — opens the interactive inline button menu (**AOSPA**, **AOSP**, **Melt**, **Bouquet**, **Status**, **Latest**). Tap to toggle Managers, SUSFS, NoMount, Droidspaces, LTO, Scope, Extra Kconfig presets (`bbr`, `ntsync`, `mglru`, `ntfs3`), Uname Hash, and Draft Release, then tap **🚀 Start Build**.
- `/latest [rom]` — shows the latest public release per ROM (or filtered by ROM) with direct ZIP download links and SHA-256.
- `/status` — shows the 6 most recent workflow runs with one-tap **🛑 Cancel** buttons for active runs.
- `/rebuild <tag|run_id> [susfs=stable] [manager=ksu] [kconfig=...] [dry]` — triggers `reproduce.yml` to rebuild an older release/run.
- `/dryrun [rom|all] [ksu|ksu-next|sukisu|bakasu|none] [susfs=...] [kconfig=...]` — triggers `dry-run.yml` fast patch & config check.
- `/id` — prints your numeric Telegram User ID (ready to paste into `TELEGRAM_ADMIN_CHAT_ID` for personal completion/failure DMs).
- `/aospa ksu susfs=stable nomount=stable droidspaces lto=full kconfig=ntsync,mglru` — instant AOSPA dispatch.
- `/aosp evolutionx ksu-next susfs=stable scope=image-only` — instant AOSP dispatch.
- `/melt susfs=stable kconfig=ntsync` or `/bouquet` — instant Pzqqt dispatch.

---

## Optional CLI Deployment (`wrangler`)
If you prefer deploying from a terminal:
```bash
cd bot
npx wrangler login
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put TELEGRAM_WEBHOOK_SECRET
npx wrangler secret put ALLOWED_USER_IDS
npx wrangler secret put GH_TOKEN
npx wrangler deploy
```

## Troubleshooting
- **Bot does not reply at all**:
  - Verify `ALLOWED_USER_IDS` in Cloudflare exactly matches your numeric Telegram User ID.
  - Run `getWebhookInfo` — confirm `url` matches your Worker URL and `last_error_message` is empty.
- **`HTTP 403` when tapping Start Build or `/latest`**:
  - Make sure `GH_TOKEN` has **Actions: Read and write** (and **Contents: Read-only** if the repository is private) for `GH_REPO`.
- **`HTTP 422` when dispatching**:
  - Make sure the branch set in `GH_REF` (default `main`) has the latest workflow files (`build-aospa.yml`, `build-aosp.yml`, `build-pzqqt.yml`, `reproduce.yml`, `dry-run.yml`).
