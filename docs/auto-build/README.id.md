# Panduan Smart Auto-Build

> [English](README.md) · **Bahasa Indonesia**

**Smart Auto-Build** ([`.github/workflows/auto-build.yml`](../../.github/workflows/auto-build.yml)) memeriksa commit terbaru upstream kernel, root manager, SUSFS, dan NoMount setiap hari memakai `git ls-remote` tanpa clone lewat [`scripts/check_autobuild.py`](../../scripts/check_autobuild.py).

- **Tidak ada perubahan?** Selesai dalam **~15 detik** tanpa membuang menit GitHub Actions.
- **Ada update upstream (atau konfigurasi kamu berubah)?** Otomatis mem-build hanya source yang berubah, mengemas ZIP AnyKernel3 (+ opsional GKI v4 `boot.img`), membuat `ota.json` & SLSA provenance, menerbitkan GitHub Release (draft atau publik), dan mengirim hasil build ke Telegram.

---

## Setup Cepat (Langkah demi Langkah)

Jadwal otomatis **mati secara default** agar kuota Actions tidak terpakai tanpa sengaja.

### Langkah 1 — Buka Repository Variables di GitHub
1. Buka repositori kamu di GitHub.
2. Masuk ke **Settings** → **Secrets and variables** → **Actions**.
3. Pindah ke tab **Variables** (bukan *Secrets*).

### Langkah 2 — Tambahkan Variable Wajib
Klik **New repository variable** lalu tambahkan minimal:

| Variable | Contoh Nilai | Fungsi |
| --- | --- | --- |
| `AUTOBUILD_ENABLED` | `true` | Mengaktifkan jadwal cron harian (`06:37 UTC` / `13:37 WIB` / `14:37 WITA`). |
| `AUTOBUILD_SOURCES` | `aospa-shadedark,evolutionx` | Daftar preset kernel dipisah koma yang dipantau & di-build paralel (maks 2 job bersamaan). |

### Langkah 3 — Tambahkan Variable Fitur Opsional
Atur fitur tambahan yang ingin otomatis disertakan setiap build:

| Variable | Default | Nilai yang Didukung / Contoh | Keterangan |
| --- | --- | --- | --- |
| `AUTOBUILD_SOURCES` | *(kosong)* | `aospa-shadedark,evolutionx,crdroid,lineage,infinityx,lunaris,pixelos` | Daftar preset dipisah koma (menggantikan `AUTOBUILD_SOURCE`). |
| `AUTOBUILD_SOURCE` | `evolutionx` | Satu preset dari `config/sources.json` | Fallback 1 source jika `AUTOBUILD_SOURCES` tidak diisi. |
| `AUTOBUILD_MANAGER` | `kernelsu-next` | `kernelsu`, `kernelsu-next`, `sukisu-nova`, `bakasu` | Root manager yang dipasang. |
| `AUTOBUILD_SUSFS` | `stable` | `none`, `latest`, `stable` | Channel SUSFS (`stable` paling aman untuk auto-build; otomatis mem-pin KernelSU resmi). |
| `AUTOBUILD_NOMOUNT` | `none` | `none`, `stable`, `dev` | Patch NoMount opsional. |
| `AUTOBUILD_DROIDSPACES` | `false` | `true`, `false` | Aktifkan patch kABI & konfigurasi container Droidspaces. |
| `AUTOBUILD_EXTRA_KCONFIG` | `""` | `ntsync, mglru`, `winlator`, `gaming`, `bbr`, `CONFIG_FOO=y` | Preset, bundle, atau opsi `CONFIG_*` dari `config/kconfig-presets.json`. |
| `AUTOBUILD_LTO` | `thin` | `thin`, `none`, `full` | Mode LTO (`thin` paling cepat & aman di runner 16 GB). |
| `AUTOBUILD_UNAME_HASH` | `true` | `true`, `false` | Set `false` untuk uname bersih tanpa hash commit maupun `-ab<run_id>` (mis. `5.10.272-calcite`). |
| `AUTOBUILD_BOOT_IMG` | `false` | `true`, `false` | Ikut mengemas file fastboot `boot.img` GKI v4 (opt-in). |
| `AUTOBUILD_POST_BOOT_TWEAKS` | `false` | `true`, `false` | Sertakan prompt Vol+/Vol- tweak pasca-boot opsional di AnyKernel3 (`MGLRU`, `TCP BBR`, `ZRAM`). |
| `AUTOBUILD_PUBLISH` | `false` | `true`, `false` | `true` langsung mempublikasikan Release (muncul di Kernel Hub & OTA); `false` membuat Draft untuk ditinjau dulu. |

### Langkah 4 — Pastikan Izin Workflow Aktif
Buka **Settings** → **Actions** → **General** → **Workflow permissions** lalu pastikan **Read and write permissions** terpilih agar job release dapat membuat GitHub Release dan tag.

### Langkah 5 — Uji Coba Pertama Secara Manual
1. Buka tab **Actions** → **Smart Auto-Build** → **Run workflow**.
2. Pilih source, manager, dan fitur (centang `force_build` jika ingin langsung memaksa build sekarang).
3. Atau jalankan lewat GitHub CLI:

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

## Contoh Konfigurasi

### Setup Harian Lengkap (AOSPA + Evolution X)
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

### Setup Minimalis Uname Bersih (1 ROM)
- `AUTOBUILD_ENABLED` = `true`
- `AUTOBUILD_SOURCES` = `aospa-shadedark`
- `AUTOBUILD_MANAGER` = `kernelsu`
- `AUTOBUILD_SUSFS` = `stable`
- `AUTOBUILD_UNAME_HASH` = `false`
- `AUTOBUILD_PUBLISH` = `false` *(cek Draft dulu sebelum publish)*

---

## Cara Kerja Deduplikasi Fingerprint

Di setiap run, `scripts/check_autobuild.py` menghitung **fingerprint** SHA-256 16 karakter dari:
- Commit SHA kernel (ditambah commit SHA manifest untuk source manifest seperti `aospa-shadedark`)
- Root manager & commit SHA-nya
- Channel SUSFS & commit SHA-nya
- Channel NoMount & commit SHA-nya (jika aktif)
- Opsi & flag aktif (`droidspaces`, `extra_kconfig`, `uname_hash`, `lto`, `build_boot_img`, `post_boot_tweaks`)

Fingerprint ini disisipkan di deskripsi setiap release auto-build (`<!-- autobuild-fingerprint:... -->`). Sebelum kompilasi, `check_autobuild.py` membandingkan fingerprint terbaru dengan release terakhir berawalan `autobuild-<device>-<source>-r*`:
- **Fingerprint sama** → langsung dilewati (`SKIP`).
- **Fingerprint berbeda** (ada commit baru di upstream ATAU kamu mengubah salah satu variable `AUTOBUILD_*`) → masuk antrean build (`BUILD`).
- **Upstream timeout / error sementara** → source ditandai `unresolved:*` dan dilewati dengan aman tanpa memicu rebuild palsu.

---

## Pengaturan Pendamping yang Disarankan

- **Jaga channel Telegram tetap bersih**: isi Secret/Variable `TELEGRAM_ADMIN_CHAT_ID` dengan ID Telegram pribadimu agar alert `Build started`, `Build failed`, dan `Build cancelled` masuk ke chat pribadi, sedangkan `TELEGRAM_CHAT_ID` khusus menerima ZIP rilis sukses (`Build succeeded`). Secara default kamu juga menerima DM ringkas saat build sukses (set `TELEGRAM_ADMIN_NOTIFY_SUCCESS=false` untuk mematikannya).
- **Pembersihan rilis lama**: jalankan [`clean-releases.yml`](../../.github/workflows/clean-releases.yml) (atau lewat Telegram `/ops`) untuk menghapus release & Git tag lama sambil menyisakan rilis terbaru per source kernel (otomatis melindungi `melt-seed`, `latest`, dan draft).
- **Ubah jam jadwal**: edit ekspresi cron di [`.github/workflows/auto-build.yml`](../../.github/workflows/auto-build.yml) (default `37 6 * * *` = 06:37 UTC / 13:37 WIB / 14:37 WITA setiap hari).

---

## Pemecahan Masalah

| Gejala | Penyebab & Solusi |
| --- | --- |
| Jadwal berjalan tapi semua job langsung skipped | `AUTOBUILD_ENABLED` belum diset ke `true` (huruf kecil semua) di tab *Variables*. |
| Job check menampilkan `SKIP (up to date)` padahal ingin rebuild | Commit upstream dan semua opsi `AUTOBUILD_*` sama dengan release `autobuild-*` terakhir. Jalankan manual dengan `force_build=true` jika ingin memaksa rebuild. |
| Source dilewati dengan `unresolved upstream ref` | Server Git remote timeout atau 404 (mis. repo upstream dihapus). Smart Auto-Build melewati source bermasalah tersebut secara aman sementara source lain tetap di-build. |
| Release masuk sebagai Draft, bukan Publik | Default `AUTOBUILD_PUBLISH` adalah `false`. Set `AUTOBUILD_PUBLISH=true` di Variables agar langsung terbit publik. |
| Ingin trigger build langsung dari Telegram | Lihat panduan bot Cloudflare Workers gratis di [`tekocheng/telegram-artifact`](https://github.com/tekocheng/telegram-artifact/blob/main/bot/README.id.md). |
