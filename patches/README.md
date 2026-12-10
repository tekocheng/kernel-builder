# Custom Kernel Patches (`patches/`)

> 🌐 **Language:** **English** | [Bahasa Indonesia](README.id.md)

Drop optional unified diff (`*.patch`) files here when an upstream kernel tree needs a temporary hotfix before compiling:

```text
patches/
├── common/             # Applied to every kernel source (sorted by filename)
│   └── 01-example.patch
├── <source_key>/       # Applied only to that source (e.g. evolutionx, lineage, bouquet, melt)
│   └── 01-hotfix.patch
└── optional/           # Opt-in feature backports (applied only when requested, e.g. ntsync)
    └── ntsync.patch
```

## How It Works

- `scripts/apply_custom_patches.py` scans `patches/common/*.patch` first, then `patches/<source_key>/*.patch` in lexicographical order.
- `patches/optional/` holds opt-in feature patches registered declaratively in `config/optional-patches.json` and applied on demand by `scripts/apply_optional_patches.py` whenever a matching Kconfig symbol is enabled via `extra_kconfig` (for example `ntsync` / `CONFIG_NTSYNC=y|m`), skipping cleanly if the upstream tree already carries those files.
- Patches are checked for idempotency (already-applied patches are skipped cleanly) and applied with `git apply` (falling back to `patch -p1 --batch --forward`).
- If no `*.patch` files exist for the active source, the automatic custom-patch stage is a no-op.
- Applied patch names are recorded in `release/custom-patches.txt` and shown in the GitHub Step Summary and build manifest.
