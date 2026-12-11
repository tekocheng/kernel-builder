#!/usr/bin/env python3
"""Build a tiny flashable AnyKernel3 restore ZIP (restore-boot-<device>.zip).

Reuses the verified AnyKernel3 scaffolding (META-INF/ + tools/ak3-core.sh + tools/busybox*)
from an existing kernel release ZIP in --artifacts-dir (or clones osm0sis/AnyKernel3 as a
fallback when the artifact ZIP uses a custom layout) and renders ak3/restore-boot.sh into
anykernel.sh.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATE = ROOT / "ak3" / "restore-boot.sh"
DEFAULT_ANYKERNEL_REPO = "osm0sis/AnyKernel3"
DEFAULT_ANYKERNEL_REF = "master"

REQUIRED_SCAFFOLD_ENTRIES = (
    "META-INF/com/google/android/update-binary",
    "META-INF/com/google/android/updater-script",
    "tools/ak3-core.sh",
    "tools/busybox",
)
KEEP_SCAFFOLD_PREFIXES = (
    "META-INF/",
    "tools/ak3-core.sh",
    "tools/busybox",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_device_names(device_key: str) -> tuple[str, str]:
    key = re.sub(r"[^A-Za-z0-9._-]", "", (device_key or "marble").strip()) or "marble"
    for suffix in (".env", ".conf"):
        cfg = ROOT / "config" / "devices" / f"{key}{suffix}"
        if cfg.is_file():
            d1 = key
            d2 = ""
            for raw in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k == "DEVICE_NAME_1" and v:
                    d1 = v
                elif k == "DEVICE_NAME_2":
                    d2 = v
            return d1, d2
    return key, ("marblein" if key == "marble" else "")


def _detect_device_key(artifacts_dir: Path) -> str:
    for manifest_name in ("build-manifest.json", "pzqqt-manifest.json"):
        for path in sorted(artifacts_dir.rglob(manifest_name)):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            dev = data.get("device")
            if isinstance(dev, dict) and str(dev.get("key") or "").strip():
                return str(dev["key"]).strip().lower()
            if isinstance(dev, str) and dev.strip():
                return dev.strip().lower()
    return "marble"


def _render_restore_script(template_path: Path, device_key: str, d1: str, d2: str) -> str:
    text = template_path.read_text(encoding="utf-8")
    text = text.replace("__KERNEL_STRING__", f"Restore Boot Backup ({device_key})")
    text = text.replace("__DEVICE_NAME_1__", d1)
    text = text.replace("__DEVICE_NAME_2__", d2)
    if not d2:
        text = re.sub(r"(?m)^device\.name2=.*\n?", "", text)
    return text


def _collect_scaffold_from_donor_zip(donor_zip: Path) -> dict[str, tuple[bytes, int]] | None:
    try:
        with zipfile.ZipFile(donor_zip, "r") as zf:
            names = set(zf.namelist())
            if not all(req in names for req in REQUIRED_SCAFFOLD_ENTRIES):
                return None
            out: dict[str, tuple[bytes, int]] = {}
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                if any(name == p or name.startswith(p) for p in KEEP_SCAFFOLD_PREFIXES):
                    # Preserve unix mode if set, default 0755 for scripts/binaries.
                    ext_attr = info.external_attr or (0o100755 << 16)
                    out[name] = (zf.read(name), ext_attr)
            return out
    except (OSError, zipfile.BadZipFile):
        return None


def _collect_scaffold_from_clone(repo: str, ref: str) -> dict[str, tuple[bytes, int]]:
    with tempfile.TemporaryDirectory(prefix="ak3-restore-") as tmp_str:
        dest = Path(tmp_str) / "ak3"
        url = repo if "://" in repo else f"https://github.com/{repo}.git"
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        subprocess.run(
            ["git", "clone", "--depth", "1", "--branch", ref, url, str(dest)],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            timeout=120,
        )
        out: dict[str, tuple[bytes, int]] = {}
        for req in REQUIRED_SCAFFOLD_ENTRIES:
            if not (dest / req).is_file():
                raise RuntimeError(f"Cloned AnyKernel3 missing required entry: {req}")
        for path in sorted(dest.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(dest).as_posix()
            if any(rel == p or rel.startswith(p) for p in KEEP_SCAFFOLD_PREFIXES):
                mode = path.stat().st_mode & 0o777
                ext_attr = (0o100000 | (mode or 0o755)) << 16
                out[rel] = (path.read_bytes(), ext_attr)
        return out


def build_restore_zip(
    artifacts_dir: Path,
    output_dir: Path,
    *,
    device: str = "",
    template: Path = DEFAULT_TEMPLATE,
    allow_clone_fallback: bool = True,
    ak3_repo: str = DEFAULT_ANYKERNEL_REPO,
    ak3_ref: str = DEFAULT_ANYKERNEL_REF,
) -> Path:
    device_key = (device or _detect_device_key(artifacts_dir)).strip().lower() or "marble"
    d1, d2 = _load_device_names(device_key)

    scaffold: dict[str, tuple[bytes, int]] | None = None
    for candidate_zip in sorted(artifacts_dir.rglob("*.zip")):
        if candidate_zip.name.lower().startswith("restore-boot-"):
            continue
        scaffold = _collect_scaffold_from_donor_zip(candidate_zip)
        if scaffold is not None:
            break

    if scaffold is None:
        if not allow_clone_fallback:
            raise RuntimeError(f"No AnyKernel3 donor ZIP found under {artifacts_dir}")
        scaffold = _collect_scaffold_from_clone(ak3_repo, ak3_ref)

    script_text = _render_restore_script(template, device_key, d1, d2)

    output_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"restore-boot-{device_key}.zip"
    zip_path = output_dir / zip_name

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel_name in sorted(scaffold):
            payload, ext_attr = scaffold[rel_name]
            zi = zipfile.ZipInfo(rel_name, date_time=(2026, 1, 1, 0, 0, 0))
            zi.external_attr = ext_attr
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, payload)
        ak_info = zipfile.ZipInfo("anykernel.sh", date_time=(2026, 1, 1, 0, 0, 0))
        ak_info.external_attr = 0o100755 << 16
        ak_info.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(ak_info, script_text.encode("utf-8"))

    sha256 = _sha256_file(zip_path)
    (output_dir / f"{zip_name}.sha256").write_text(f"{sha256}  {zip_name}\n", encoding="utf-8")
    return zip_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts-dir", type=Path, required=True, help="Directory holding build artifacts")
    parser.add_argument("--output-dir", type=Path, required=True, help="Destination directory for restore-boot-<device>.zip")
    parser.add_argument("--device", default="", help="Optional device key override (auto-detected from manifests)")
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE, help="Restore AnyKernel3 script template")
    parser.add_argument("--no-clone-fallback", action="store_true", help="Fail instead of cloning AnyKernel3 when no donor ZIP is found")
    args = parser.parse_args(argv)

    zip_path = build_restore_zip(
        args.artifacts_dir,
        args.output_dir,
        device=args.device,
        template=args.template,
        allow_clone_fallback=not args.no_clone_fallback,
    )
    print(f"Built restore ZIP: {zip_path} ({zip_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
