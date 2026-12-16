# Panduan Operasional Maintainer, Watchdog & Pemulihan State

> **Bahasa:** [English](README.md) · **Bahasa Indonesia**

Panduan ini membahas pemantau masa aktif token, penarikan darurat rilis bermasalah (`/yank`), tombol 1-tap admin saat upstream update, serta backup dan restore state internal.

---

## 1. Watchdog Masa Aktif Token (`CORE_REPO_TOKEN` & `GH_TOKEN`)

Fine-grained PAT GitHub bisa kedaluwarsa diam-diam jika lupa diperpanjang. Kedua token utama kini dipantau otomatis:

- **`CORE_REPO_TOKEN`** (`.github/workflows/check-updates.yml` -> `scripts/check_token_expiry.py`):
  - Dicek harian pukul `05:23 UTC` terhadap `CORE_REPO`.
  - Membaca header `github-authentication-token-expiration` dari respons GitHub API tanpa pernah mencetak isi token.
  - Mengirim **DM khusus Admin** (`TELEGRAM_ADMIN_CHAT_ID`) bila statusnya `expiring` (`<= 14` hari tersisa), `expired`, atau `error` (tidak pernah masuk ke `TELEGRAM_CHAT_ID`).
- **`GH_TOKEN`** (Cloudflare Worker `bot/worker.js`):
  - Ditampilkan di `/health` (`GH_TOKEN Expiry: ...`).
  - Dicek otomatis setiap Worker Cron `17 */2 * * *`: jika sisa `<= 14` hari atau sudah expired, bot mengirim peringatan DM ke `ALLOWED_USER_IDS` maks sekali sehari (`02:17 UTC`), sekaligus mengirim alert DM bila Worker Cron gagal memicu `news-feed.yml`.

---

## 2. Penarikan Rilis Darurat (`/yank`)

Gunakan `/yank` jika build yang sudah terlanjur terbit ternyata bootloop atau bermasalah:

### Dari Bot Telegram
```text
/yank <tag> [alasan] [--announce] [dry]
```
- Menampilkan preview konfirmasi 2 langkah (`Tag`, `Mode`, `Channel notice`, dan `Reason`).
- Saat dikonfirmasi, bot memicu `.github/workflows/channel-manager.yml` dengan `action=yank-release`.

### Yang Dikerjakan `yank-release` (`scripts/telegram_channel_manager.py`)
1. Mengembalikan GitHub Release menjadi **`draft: true`** dengan awalan `[YANKED] ` pada judulnya, sehingga langsung hilang dari halaman rilis publik, **Web Kernel Hub**, dan cek **`ota.json`**.
2. Menyisipkan marker `<!-- kb-yanked:... -->` dan banner `> **YANKED (...):** <alasan>` di catatan rilis.
3. Menghapus slot terkait di `telegram-channel-state` dan menyegarkan pesan ter-pin **Latest Releases Index** secara in-place (tanpa `unpinAllChatMessages`).
4. Jika memakai `--announce` (`announce_yank=true`), mengirim 1 pesan peringatan singkat tanpa emoji (`Release Pulled`) di `TELEGRAM_CHAT_ID` agar user memakai rilis sebelumnya atau ZIP backup `/sdcard/<device>-kernel-backup/`.
5. Tag internal terlindungi (`melt-seed`, `latest`, `telegram-channel-state`, `telegram-news-state`) otomatis ditolak.

---

## 3. Notifikasi Admin 1-Tap Build (`admin_build_actions`)

Untuk feed yang memasang `admin_build_actions` di `config/news-feeds.json` ([`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact)) (`aospa-kernel`, `aospa-modules`, `evox-66`, `pixelos-66`, `kernelsu`, `susfs-510`, `susfs-66`, `nomount`):
- Channel publik tetap menerima berita bersih tanpa tombol/link builder.
- **`TELEGRAM_ADMIN_CHAT_ID`** menerima ringkasan update beserta tombol 1-tap (`Build AOSPA`, `Build AOSPA LKM`, `Build EvoX`, `Pre-Flight AOSPA`, `Pre-Flight EvoX`, `Pre-Flight PixelOS`, `Check SUSFS Pins`) yang terhubung langsung ke bot Telegram.

---

## 4. Backup & Restore State Internal (`.github/workflows/state-backup.yml`)

Draft release tersembunyi (`telegram-news-state` & `telegram-channel-state`) menyimpan daftar item terlihat, feed yang di-mute, dan ID pesan ter-pin:
- **Export Mingguan Otomatis**: Jalan tiap Minggu pukul `02:19 UTC` via `scripts/state_backup.py export` lalu mengunggah artifact JSON terverifikasi SHA-256 (`kb-state-backup`, retensi 90 hari).
- **Backup Manual**: Jalankan `/ops` -> **State Backup**, atau lewat **Actions -> State Backup & Restore -> Run workflow (`action=backup`)**.
- **Restore**: Jalankan **Actions -> State Backup & Restore -> Run workflow (`action=restore`)** dengan mengisi `backup_run_id` angka dan `scope` (`all`, `news`, atau `channel`; centang `dry_run` untuk uji checksum lebih dulu).

---

## 5. Daftar Jadwal Cron di Luar Jam Puncak (`Off-Peak`)

Semua jadwal memakai menit ganjil agar terhindar dari antrean padat GitHub setiap menit `:00`:

| Workflow / Pemicu | Jadwal (UTC) | Fungsi |
| --- | --- | --- |
| Cloudflare Worker Cron (`bot/wrangler.toml`) | `17 */2 * * *` | Poll news feed utama tiap 2 jam (`scheduled_trigger=true`, jeda anti-dobel 15 menit) |
| `state-backup.yml` | `19 2 * * 0` | Backup mingguan `telegram-news-state` & `telegram-channel-state` tiap Minggu |
| `compat-matrix.yml` | `29 3 * * 1` | Matriks kompatibilitas mingguan setiap Senin |
| `cleanup.yml` | `13 4 * * *` | Pembersihan ccache & run lama harian |
| `check-updates.yml` | `23 5 * * *`, `23 17 * * *` | Cek SUSFS/NoMount/AOSPA LKM/patch + watchdog `CORE_REPO_TOKEN` |
| `auto-build.yml` | `37 6 * * *` | Cek Smart Auto-Build harian (butuh `AUTOBUILD_ENABLED=true`) |
| `weekly-digest.yml` | `41 9 * * 0` | Rekap mingguan hari Minggu (butuh `WEEKLY_DIGEST_ENABLED=true`) |
| `news-feed.yml` (`telegram-artifact`) | `47 */4 * * *` | Cadangan poll news feed bawaan GitHub Actions di `tekocheng/telegram-artifact` |
