# Custom Kernel Patches (`patches/`)

Drop optional unified diff (`*.patch`) files here when an upstream kernel tree needs a temporary hotfix before compiling:

```text
patches/
├── common/             # Applied to every kernel source (sorted by filename)
│   └── 01-example.patch
└── <source_key>/       # Applied only to that source (e.g. evolutionx, lineage, bouquet, melt)
    └── 01-hotfix.patch
```

## How It Works

- `scripts/apply_custom_patches.py` scans `patches/common/*.patch` first, then `patches/<source_key>/*.patch` in lexicographical order.
- Patches are checked for idempotency (already-applied patches are skipped cleanly) and applied with `git apply` (falling back to `patch -p1 --batch --forward`).
- If no `*.patch` files exist for the active source, this stage is a no-op.
- Applied patch names are recorded in `release/custom-patches.txt` and shown in the GitHub Step Summary and build manifest.
