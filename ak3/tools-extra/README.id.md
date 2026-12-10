# Tools Tambahan AnyKernel3 untuk Installer Patch-Menu

> 🌐 **Bahasa:** [English](README.md) | **Bahasa Indonesia**

Biner Android statis prebuilt yang hanya dipakai oleh `ak3/anykernel-patch.sh` (`build_scope=image-menu`). Keduanya disalin ke direktori `tools/` di dalam ZIP hasil build.

| File | Keterangan | Fungsi |
|---|---|---|
| `hpatchz` | Patcher [HDiffPatch](https://github.com/sisong/HDiffPatch), aarch64, statis | menerapkan `bs_patches/*.p` ke stock `Image` |
| `keycheck` | Pembaca tombol volume, ARM, statis | menu pilihan Vol+ / Vol- |

Keduanya diambil dari paket AnyKernel3 Bouquet Kernel v5.3 (`Pzqqt/android_kernel_xiaomi_marble`). Kamu boleh menggantinya dengan hasil build sendiri; pertahankan nama filenya.

SHA-256:

    sha256sum ak3/tools-extra/*
