#!/usr/bin/env python3
"""Repack an upstream NoMount release ZIP with a marble-built nomount.ko.

Removes generic GKI LKMs, strips updateJson so managers do not overwrite the
marble module, validates driver ABI against customize.sh NM_REQUIRED_VER, and
verifies ELF + ZIP integrity on the repacked output.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ELF_MAGIC = b"\x7fELF"


def nomount_ko_name_from_vermagic(vermagic: str, default_kver: str = "5.10", default_akver: str = "android12") -> str:
    kver_m = re.match(r"^(\d+\.\d+)", vermagic.strip())
    akver_m = re.search(r"(android\d+)", vermagic)
    kver = kver_m.group(1) if kver_m else default_kver
    akver = akver_m.group(1) if akver_m else default_akver
    return f"nomount-{akver}-{kver}.ko"


def _github_get_json(url: str, token: str = "") -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "kernel-builder-aospa-lkm",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download_file(url: str, dest: Path, token: str = "") -> None:
    headers = {"User-Agent": "kernel-builder-aospa-lkm"}
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out)


def _fetch_upstream_release(repo: str, tag: str, token: str, dest: Path) -> str:
    data = None
    if tag:
        try:
            data = _github_get_json(f"https://api.github.com/repos/{repo}/releases/tags/{tag}", token)
        except urllib.error.URLError:
            print(f"::warning::No release asset found for {repo} tag '{tag}'; falling back to latest release", file=sys.stderr)
            data = None
    if data is None:
        data = _github_get_json(f"https://api.github.com/repos/{repo}/releases/latest", token)
    assets = [a for a in data.get("assets", []) if str(a.get("name", "")).endswith(".zip")]
    if not assets:
        raise SystemExit(f"No .zip asset found in {repo} release")
    release_tag = str(data.get("tag_name", "") or tag or "latest")
    url = str(assets[0]["browser_download_url"])
    print(f"Downloading upstream NoMount release ({release_tag}): {url}")
    _download_file(url, dest, token)
    return release_tag


def _safe_extract_zip(src_zip: Path, dst_dir: Path) -> None:
    import stat

    dst_real = os.path.realpath(dst_dir)
    with zipfile.ZipFile(src_zip, "r") as zf:
        for info in zf.infolist():
            mode = (info.external_attr >> 16) & 0o170000
            if stat.S_ISLNK(mode):
                raise SystemExit(f"Symlink entry not allowed in upstream ZIP: {info.filename}")
            if info.filename.startswith(("/", "\\")) or "\\" in info.filename or "\x00" in info.filename:
                raise SystemExit(f"Unsafe path in upstream ZIP: {info.filename}")
            target = os.path.realpath(os.path.join(dst_real, info.filename))
            if target != dst_real and not target.startswith(dst_real + os.sep):
                raise SystemExit(f"Unsafe path in upstream ZIP: {info.filename}")
            zf.extract(info, dst_real)
            perm = (info.external_attr >> 16) & 0o777
            if perm and not info.is_dir() and not os.path.islink(target):
                os.chmod(target, perm)


def _parse_required_abi(customize_path: Path) -> int | None:
    text = customize_path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"(?m)^NM_REQUIRED_VER=(\d+)", text)
    return int(m.group(1)) if m else None


def _parse_driver_abi(nomount_h: Path) -> int | None:
    if not nomount_h.is_file():
        return None
    text = nomount_h.read_text(encoding="utf-8", errors="replace")
    m = re.search(r'(?m)^#define\s+NOMOUNT_BASE_VERSION\s+"?(\d+)"?', text)
    return int(m.group(1)) if m else None


def repack_nomount(
    *,
    nomount_ko: Path,
    out_zip: Path,
    source_branch: str,
    vermagic: str = "",
    ko_name: str = "",
    upstream_zip: Path | None = None,
    nomount_repo: str = "maxsteeel/nomount",
    nomount_tag: str = "",
    nomount_src_dir: Path | None = None,
    config_file: Path | None = None,
    token: str = "",
) -> dict[str, str]:
    if not nomount_ko.is_file() or nomount_ko.stat().st_size == 0:
        raise SystemExit(f"Missing or empty nomount.ko: {nomount_ko}")
    if nomount_ko.read_bytes()[:4] != ELF_MAGIC:
        raise SystemExit(f"Invalid ELF header in {nomount_ko}")

    default_kver, default_akver = "5.10", "android12"
    if config_file and config_file.is_file():
        cfg = json.loads(config_file.read_text(encoding="utf-8"))
        nm_cfg = cfg.get("nomount", {})
        default_kver = str(nm_cfg.get("default_kver", default_kver))
        default_akver = str(nm_cfg.get("default_akver", default_akver))

    resolved_ko_name = ko_name.strip() or nomount_ko_name_from_vermagic(vermagic, default_kver, default_akver)
    ko_rel_path = f"lkm/{resolved_ko_name}"

    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        src_archive = work / "upstream.zip"
        if upstream_zip is not None:
            shutil.copy2(upstream_zip, src_archive)
            release_tag = nomount_tag or "local"
        else:
            release_tag = _fetch_upstream_release(nomount_repo, nomount_tag, token, src_archive)

        mod_dir = work / "mod"
        mod_dir.mkdir()
        _safe_extract_zip(src_archive, mod_dir)

        prop_path = mod_dir / "module.prop"
        customize_path = mod_dir / "customize.sh"
        if not prop_path.is_file() or not customize_path.is_file():
            raise SystemExit("Upstream NoMount ZIP is missing module.prop or customize.sh")

        required_abi = _parse_required_abi(customize_path)
        driver_abi = _parse_driver_abi(nomount_src_dir / "nomount.h") if nomount_src_dir else None
        if required_abi is not None and driver_abi is not None:
            if driver_abi < required_abi:
                raise SystemExit(
                    f"Compiled NoMount driver ABI v{driver_abi} is older than module NM_REQUIRED_VER v{required_abi}"
                )
            print(f"NoMount ABI check passed: driver v{driver_abi} >= required v{required_abi}")

        lkm_dir = mod_dir / "lkm"
        lkm_dir.mkdir(exist_ok=True)
        for existing_ko in lkm_dir.glob("nomount*.ko"):
            existing_ko.unlink()
        shutil.copy2(nomount_ko, mod_dir / ko_rel_path)

        suffix = f" [marble-{source_branch}]"
        out_lines = []
        for raw_line in prop_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if raw_line.startswith("updateJson="):
                continue
            if raw_line.startswith("version=") and suffix not in raw_line:
                raw_line = f"{raw_line}{suffix}"
            out_lines.append(raw_line)
        prop_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")

        out_zip.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = out_zip.with_suffix(".zip.tmp")
        with zipfile.ZipFile(tmp_out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for root_dir, dirs, files in os.walk(mod_dir):
                dirs.sort()
                files.sort()
                for fname in files:
                    full = os.path.join(root_dir, fname)
                    rel = os.path.relpath(full, mod_dir).replace(os.sep, "/")
                    st = os.stat(full)
                    zi = zipfile.ZipInfo(rel)
                    zi.create_system = 3
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    zi.external_attr = (stat.S_IFREG | (st.st_mode & 0o777)) << 16
                    with open(full, "rb") as fh:
                        zf.writestr(zi, fh.read(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

        with zipfile.ZipFile(tmp_out, "r") as zf:
            if zf.testzip() is not None:
                tmp_out.unlink(missing_ok=True)
                raise SystemExit("Repacked NoMount ZIP failed CRC verification")
            names = set(zf.namelist())
            for req in ("module.prop", "customize.sh", ko_rel_path):
                if req not in names:
                    tmp_out.unlink(missing_ok=True)
                    raise SystemExit(f"Repacked NoMount ZIP missing required entry: {req}")
            if zf.read(ko_rel_path)[:4] != ELF_MAGIC:
                tmp_out.unlink(missing_ok=True)
                raise SystemExit(f"Repacked {ko_rel_path} failed ELF magic check")
            stray = [n for n in names if n.startswith("lkm/nomount") and n.endswith(".ko") and n != ko_rel_path]
            if stray:
                tmp_out.unlink(missing_ok=True)
                raise SystemExit(f"Repacked ZIP still contains unexpected LKMs: {stray}")

        tmp_out.replace(out_zip)

    print(f"Repacked NoMount module ({release_tag}) -> {out_zip} ({ko_rel_path}, {out_zip.stat().st_size} bytes)")
    return {
        "NOMOUNT_MODULE_ZIP": str(out_zip.resolve()),
        "NOMOUNT_KO_PATH": ko_rel_path,
        "NOMOUNT_ABI_VERSION": "" if driver_abi is None else str(driver_abi),
        "NOMOUNT_REQUIRED_ABI": "" if required_abi is None else str(required_abi),
        "NOMOUNT_RELEASE_TAG": release_tag,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Repack NoMount metamodule ZIP with marble nomount.ko.")
    parser.add_argument("--nomount-ko", type=Path, required=True)
    parser.add_argument("--out-zip", type=Path, default=None)
    parser.add_argument("--source-branch", default="calcite")
    parser.add_argument("--vermagic", default="")
    parser.add_argument("--ko-name", default="")
    parser.add_argument("--upstream-zip", type=Path, default=None)
    parser.add_argument("--nomount-repo", default="maxsteeel/nomount")
    parser.add_argument("--nomount-tag", default="")
    parser.add_argument("--nomount-ref", default="")
    parser.add_argument("--nomount-src-dir", type=Path, default=None)
    parser.add_argument("--config-file", type=Path, default=Path("config/aospa-lkm.json"))
    parser.add_argument("--github-env", type=Path, default=None)
    args = parser.parse_args(argv)

    out_zip = args.out_zip
    if out_zip is None:
        raw_label = args.nomount_tag.strip() or (f"g{args.nomount_ref[:8]}" if args.nomount_ref else "local")
        label = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_label).strip("-") or "local"
        out_zip = Path(f"NoMount-marble-{args.source_branch}-{label}.zip")

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    meta = repack_nomount(
        nomount_ko=args.nomount_ko,
        out_zip=out_zip,
        source_branch=args.source_branch,
        vermagic=args.vermagic,
        ko_name=args.ko_name,
        upstream_zip=args.upstream_zip,
        nomount_repo=args.nomount_repo,
        nomount_tag=args.nomount_tag,
        nomount_src_dir=args.nomount_src_dir,
        config_file=args.config_file,
        token=token,
    )
    gh_env = args.github_env or (Path(os.environ["GITHUB_ENV"]) if os.environ.get("GITHUB_ENV") else None)
    if gh_env is not None:
        with open(gh_env, "a", encoding="utf-8") as fh:
            for key, val in meta.items():
                if val:
                    fh.write(f"{key}={val}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
