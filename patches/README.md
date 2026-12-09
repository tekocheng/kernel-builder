# Custom Kernel Patches (`patches/`)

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
- `patches/optional/` holds opt-in feature patches invoked on demand — for example, `patches/optional/ntsync.patch` is applied automatically by `scripts/apply_ntsync.py` whenever `extra_kconfig` includes `ntsync` (or `CONFIG_NTSYNC=y|m`), and skipped cleanly if the tree already carries `drivers/misc/ntsync.c` upstream.
- Patches are checked for idempotency (already-applied patches are skipped cleanly) and applied with `git apply` (falling back to `patch -p1 --batch --forward`).
- If no `*.patch` files exist for the active source, the automatic custom-patch stage is a no-op.
- Applied patch names are recorded in `release/custom-patches.txt` and shown in the GitHub Step Summary and build manifest.
