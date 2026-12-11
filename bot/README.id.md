# Telegram Build Bot (Cloudflare Workers)

> 🌐 **Bahasa:** [English](README.md) | **Bahasa Indonesia**

Jalankan build kernel (`AOSPA`, `AOSP`, `Melt`, `Bouquet`), cek `/latest` release, `/rebuild` rilis lama, jalankan `/dryrun` matriks, pantau `/status`, cek `/id`, dan `/cancel` workflow langsung dari Telegram — **gratis 24/7**, tanpa VPS, tanpa kartu kredit, dan tanpa database tambahan (stateless).

---

## Panduan Setup Lengkap (Bisa Langsung dari Browser HP)

### Langkah 1 — Cari Telegram User ID Kamu
Supaya orang lain tidak bisa memicu build di repo kamu, bot hanya merespons User ID yang terdaftar di `ALLOWED_USER_IDS`.
1. Buka Telegram, chat bot `@userinfobot` (atau `@RawDataBot`).
2. Salin angka **Id** kamu (contoh: `123456789`).

### Langkah 2 — Buat GitHub Fine-Grained PAT (Token Khusus Actions)
1. Buka: https://github.com/settings/personal-access-tokens/new
2. Isi **Token name**: `kernel-builder-tg-bot`
3. **Expiration**: pilih sesuai keinginan (misal 90 hari atau 1 tahun).
4. **Repository access**: pilih **Only select repositories** → pilih `tekocheng/kernel-builder`.
5. **Permissions → Repository permissions**:
   - **Actions** → pilih **Read and write** *(wajib untuk menjalankan, memantau, dan membatalkan workflow)*.
   - **Contents** → pilih **Read-only** *(opsional untuk repo publik karena `/latest` punya fallback anonim; wajib jika repo private)*.
6. Klik **Generate token** lalu salin token yang diawali `github_pat_...`.

### Langkah 3 — Deploy Worker di Cloudflare (Gratis)
1. Login / daftar gratis di https://dash.cloudflare.com
2. Di menu kiri, buka **Compute (Workers) → Workers & Pages**.
3. Klik **Create** → pilih **Start with Hello World!**.
4. Beri nama worker (contoh: `kernel-builder-bot`), lalu klik **Deploy**.
5. Setelah selesai, klik **Edit code**.
6. Hapus semua kode bawaan, lalu **copy-paste seluruh isi file `bot/worker.js`** dari repo ini.
7. Klik **Deploy** (pojok kanan atas).
8. Catat URL worker kamu, bentuknya:
   `https://kernel-builder-bot.<subdomain-kamu>.workers.dev`
   *(Coba buka URL tersebut di browser: harus muncul tulisan `kernel-builder telegram bot ok`.)*

### Langkah 4 — Isi Secrets & Variables di Cloudflare
1. Kembali ke halaman worker `kernel-builder-bot` → tab **Settings** → **Variables and Secrets** → klik **+ Add**.
2. Tambahkan **5 item** berikut:

| Nama | Type | Isi |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | **Secret** | Token bot dari `@BotFather` (boleh bot yang sama dengan notifikasi build) |
| `TELEGRAM_WEBHOOK_SECRET` | **Secret** | Password acak buatanmu sendiri, misal `kb_secret_98421xYz` (huruf/angka/`_`/`-` saja) |
| `ALLOWED_USER_IDS` | **Secret** | Telegram User ID dari Langkah 1 (bisa lebih dari satu, pisahkan koma) |
| `GH_TOKEN` | **Secret** | Token `github_pat_...` dari Langkah 2 |
| `GH_REPO` | **Text** | `tekocheng/kernel-builder` |

3. Klik **Deploy / Save** agar secret aktif.

### Langkah 5 — Sambungkan Bot Telegram ke Worker (`setWebhook`)
Jalankan 1 perintah ini di Termux (ganti 3 nilai di dalamnya sesuai milikmu):

```bash
curl -sS -X POST "https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/setWebhook" \
  -d "url=https://kernel-builder-bot.<subdomain>.workers.dev" \
  -d "secret_token=<TELEGRAM_WEBHOOK_SECRET>"
```

Jika berhasil, responsnya akan seperti ini:
```json
{"ok":true,"result":true,"description":"Webhook was set"}
```

*(Opsional)* Cek status webhook kapan saja:
```bash
curl -sS "https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/getWebhookInfo"
```

### Langkah 6 — Tes di Telegram!
Buka chat dengan bot kamu di Telegram, lalu ketik:
- `/build` → muncul menu tombol interaktif (**AOSPA**, **AOSP**, **Melt**, **Bouquet**, **Status**, **Latest**). Tinggal tap-tap opsi (Manager, SUSFS, NoMount, Droidspaces, LTO, Scope, Extra Kconfig, Draft) lalu tap **🚀 Start Build**.
- `/latest [rom]` → tampilkan release terbaru per ROM (atau filter ROM tertentu) lengkap dengan link download ZIP & SHA-256.
- `/status` → lihat 6 run terbaru + tombol **🛑 Cancel** langsung untuk build yang sedang jalan.
- `/rebuild <tag|run_id> [susfs=stable] [manager=ksu] [kconfig=...] [dry]` → jalankan `reproduce.yml` untuk build ulang rilis/run lama.
- `/dryrun [rom|all] [ksu|ksu-next|sukisu|bakasu|none] [susfs=...] [kconfig=...]` → jalankan `dry-run.yml` uji cepat patch & config.
- `/id` → tampilkan Telegram User ID kamu (tinggal tempel ke `TELEGRAM_ADMIN_CHAT_ID` agar dapat DM pribadi saat build selesai/gagal).
- `/aospa ksu susfs=stable nomount=stable droidspaces lto=full kconfig=ntsync,mglru` → langsung jalan tanpa menu.
- `/aosp evolutionx ksu-next susfs=stable scope=image-only` → langsung build AOSP.
- `/melt susfs=stable kconfig=ntsync` atau `/bouquet` → langsung build Pzqqt.

---

## Opsi Deploy via CLI (`wrangler`)
Jika ingin deploy lewat terminal:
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
- **Bot tidak membalas sama sekali**:
  - Cek `ALLOWED_USER_IDS` di Cloudflare apakah sudah sama persis dengan User ID kamu.
  - Jalankan `getWebhookInfo` — pastikan `url` sesuai dan `last_error_message` kosong.
- **Error `HTTP 403` saat klik Start Build atau `/latest`**:
  - Pastikan `GH_TOKEN` punya izin **Actions: Read and write** (dan **Contents: Read-only** jika repo private) pada `GH_REPO`.
- **Error `HTTP 422`**:
  - Pastikan branch `GH_REF` (default `main`) sudah memiliki workflow terbaru (`build-aospa.yml`, `build-aosp.yml`, `build-pzqqt.yml`, `reproduce.yml`, `dry-run.yml`).
