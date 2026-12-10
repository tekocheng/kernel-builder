# Patch Kernel Kustom (`patches/`)

> 🌐 **Bahasa:** [English](README.md) | **Bahasa Indonesia**

Letakkan file unified diff (`*.patch`) opsional di sini saat sebuah kernel tree upstream membutuhkan perbaikan sementara sebelum dikompilasi:

```text
patches/
├── common/             # Diterapkan ke semua sumber kernel (urut nama file)
│   └── 01-example.patch
├── <source_key>/       # Diterapkan hanya untuk sumber tertentu (mis. evolutionx, lineage, bouquet, melt)
│   └── 01-hotfix.patch
└── optional/           # Backport fitur opt-in (diterapkan hanya saat diminta, mis. ntsync)
    └── ntsync.patch
```

## Cara Kerjanya

- `scripts/apply_custom_patches.py` memindai `patches/common/*.patch` lebih dulu, lalu `patches/<source_key>/*.patch` berdasarkan urutan alfabet.
- `patches/optional/` berisi patch fitur opt-in yang didaftarkan secara deklaratif di `config/optional-patches.json` dan diterapkan sesuai permintaan oleh `scripts/apply_optional_patches.py` setiap kali simbol Kconfig yang cocok diaktifkan lewat `extra_kconfig` (misalnya `ntsync` / `CONFIG_NTSYNC=y|m`), serta dilewati secara bersih jika tree upstream sudah memilikinya.
- Patch diperiksa idempotensinya (patch yang sudah terpasang dilewati tanpa error) dan diterapkan dengan `git apply` (fallback ke `patch -p1 --batch --forward`).
- Jika tidak ada file `*.patch` untuk source yang aktif, tahap custom-patch otomatis menjadi no-op.
- Nama patch yang diterapkan dicatat di `release/custom-patches.txt` dan ditampilkan pada GitHub Step Summary serta build manifest.
