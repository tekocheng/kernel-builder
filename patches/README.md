# Custom Kernel Patches (`patches/`)

Add optional unified diff (`*.patch`) files here when an upstream kernel needs a temporary fix before building:

```text
patches/
├── common/             # Applied to every source (sorted by filename)
│   └── 01-example.patch
├── <source_key>/       # Applied only to that source (for example evolutionx, lineage, bouquet, melt)
│   └── 01-hotfix.patch
└── optional/           # Opt-in backports applied only when requested (for example ntsync)
    └── ntsync.patch
```

## How it works

- `scripts/apply_custom_patches.py` applies `patches/common/*.patch` first, then `patches/<source_key>/*.patch`, in filename order.
- `scripts/apply_optional_patches.py` applies entries from `patches/optional/` listed in `config/optional-patches.json` when `extra_kconfig` enables a matching symbol (such as `ntsync` or `CONFIG_NTSYNC=y|m`). It skips the patch if the kernel tree already contains those files.
- The script skips patches that are already applied, runs `git apply`, and falls back to `patch -p1 --batch --forward`.
- If the active source has no `*.patch` files, the custom-patch stage does nothing.
- The build writes applied patch names to `release/custom-patches.txt`, the Step Summary, and the build manifest.
