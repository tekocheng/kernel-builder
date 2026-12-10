#!/usr/bin/env python3
"""Audit built kernel Image, modules/DTBs, and final .config highlights into JSON."""

from __future__ import annotations

import argparse
import json
import re
import tarfile
from pathlib import Path
from typing import Any

CONFIG_SET_RE = re.compile(r"^CONFIG_([A-Z][A-Z0-9_]*)=(.*)$")
CONFIG_UNSET_RE = re.compile(r"^#\s+CONFIG_([A-Z][A-Z0-9_]*)\s+is not set\s*$")
DEFAULT_BOOT_PARTITION_LIMIT_BYTES = 192 * 1024 * 1024  # 192 MiB (SM8450 / marble boot_a/boot_b)
DEFAULT_IMAGE_WARN_BYTES = 96 * 1024 * 1024  # 96 MiB sanity threshold for uncompressed kernel Image


def parse_config(config_file: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not config_file.is_file():
        return values
    for raw in config_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        m_set = CONFIG_SET_RE.match(line)
        if m_set:
            values[m_set.group(1)] = m_set.group(2)
            continue
        m_unset = CONFIG_UNSET_RE.match(line)
        if m_unset:
            values[m_unset.group(1)] = "n"
    return values


def _count_tar_suffix(tar_path: Path, suffix: str) -> int:
    if not tar_path.is_file():
        return 0
    try:
        with tarfile.open(tar_path, "r:*") as archive:
            return sum(1 for member in archive.getmembers() if member.isfile() and member.name.endswith(suffix))
    except (OSError, tarfile.TarError):
        return 0


def _count_dir_suffix(directory: Path, suffixes: tuple[str, ...], exact_names: tuple[str, ...] = ()) -> int:
    if not directory.is_dir():
        return 0
    return sum(
        1
        for path in directory.rglob("*")
        if path.is_file() and (path.name.endswith(suffixes) or path.name in exact_names)
    )


def _unquote(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        return val[1:-1]
    return val


def summarize_config_highlights(cfg: dict[str, str]) -> dict[str, Any]:
    if not cfg:
        return {}

    if cfg.get("LTO_CLANG_FULL") == "y":
        lto = "full"
    elif cfg.get("LTO_CLANG_THIN") == "y":
        lto = "thin"
    elif cfg.get("LTO_NONE") == "y" or cfg.get("LTO_CLANG_NONE") == "y":
        lto = "none"
    else:
        lto = "unknown"

    cfi = "y" if (cfg.get("CFI_CLANG") == "y" or cfg.get("CFI") == "y") else "n"
    scs = "y" if cfg.get("SHADOW_CALL_STACK") == "y" else "n"
    ksu = cfg.get("KSU", "n")
    susfs = cfg.get("KSU_SUSFS", "n")
    nomount = cfg.get("NOMOUNT", "n")
    tcp_cong = _unquote(cfg.get("DEFAULT_TCP_CONG", ""))

    feature_checks = (
        ("bbr", cfg.get("TCP_CONG_BBR") == "y"),
        ("wireguard", cfg.get("WIREGUARD") in {"y", "m"}),
        ("ntfs3", cfg.get("NTFS3_FS") in {"y", "m"}),
        ("exfat", cfg.get("EXFAT_FS") in {"y", "m"}),
        ("erofs", cfg.get("EROFS_FS") in {"y", "m"}),
        ("bpf_jit", cfg.get("BPF_JIT_ALWAYS_ON") == "y"),
        ("zram", cfg.get("ZRAM") in {"y", "m"}),
        ("overlayfs", cfg.get("OVERLAY_FS") in {"y", "m"}),
        ("ntsync", cfg.get("NTSYNC") in {"y", "m"}),
        ("mglru", cfg.get("LRU_GEN") == "y" and cfg.get("LRU_GEN_ENABLED") == "y"),
        ("uinput", cfg.get("INPUT_UINPUT") in {"y", "m"}),
        ("uhid", cfg.get("UHID") in {"y", "m"}),
        ("hid_gadget", cfg.get("USB_CONFIGFS_F_HID") in {"y", "m"}),
        ("cifs", cfg.get("CIFS") in {"y", "m"}),
    )
    enabled_features = [name for name, active in feature_checks if active]

    tracked_keys = (
        "LTO_CLANG",
        "LTO_CLANG_FULL",
        "LTO_CLANG_THIN",
        "LTO_NONE",
        "LTO_CLANG_NONE",
        "CFI_CLANG",
        "CFI",
        "SHADOW_CALL_STACK",
        "KSU",
        "KSU_SUSFS",
        "NOMOUNT",
        "DEFAULT_TCP_CONG",
        "TCP_CONG_BBR",
        "TCP_CONG_WESTWOOD",
        "TCP_CONG_CUBIC",
        "WIREGUARD",
        "NTFS3_FS",
        "EXFAT_FS",
        "EROFS_FS",
        "OVERLAY_FS",
        "F2FS_FS",
        "ZRAM",
        "ZRAM_DEF_COMP",
        "BPF_JIT_ALWAYS_ON",
        "NTSYNC",
        "LRU_GEN",
        "LRU_GEN_ENABLED",
        "INPUT_UINPUT",
        "UHID",
        "USB_NET_CDC_NCM",
        "SYSVIPC",
        "POSIX_MQUEUE",
        "IPC_NS",
        "PID_NS",
        "DEVTMPFS",
        "CGROUP_PIDS",
        "CGROUP_DEVICE",
        "PREEMPT",
        "PREEMPT_RT",
        "HZ",
        "MI_THERMAL_MULTI_CHARGE",
        "USB_CONFIGFS_F_HID",
        "CIFS",
    )
    tracked_config = {
        key: _unquote(cfg[key])
        for key in tracked_keys
        if key in cfg and cfg[key] != "n"
    }

    return {
        "lto": lto,
        "cfi": cfi,
        "scs": scs,
        "ksu": ksu,
        "susfs": susfs,
        "nomount": nomount,
        "tcp_cong": tcp_cong,
        "features": enabled_features,
        "tracked": tracked_config,
    }


def _collect_menu_patches(patch_dir: Path | None) -> list[dict[str, Any]]:
    if patch_dir is None or not patch_dir.is_dir():
        return []
    patches: list[dict[str, Any]] = []
    for path in sorted(patch_dir.glob("*.p")):
        if path.is_file():
            patches.append({"name": path.name, "size_bytes": path.stat().st_size})
    return patches


def build_kernel_audit(
    *,
    config_file: Path | None = None,
    image_path: Path | None = None,
    modules_tar: Path | None = None,
    modules_dirs: list[Path] | None = None,
    dtbs_tar: Path | None = None,
    dtbs_dirs: list[Path] | None = None,
    patch_dir: Path | None = None,
    boot_limit_bytes: int = DEFAULT_BOOT_PARTITION_LIMIT_BYTES,
    image_warn_bytes: int = DEFAULT_IMAGE_WARN_BYTES,
) -> dict[str, Any]:
    image_name = ""
    image_size_bytes = 0
    if image_path is not None and image_path.is_file():
        image_name = image_path.name
        image_size_bytes = image_path.stat().st_size

    modules_count = 0
    if modules_tar is not None:
        modules_count += _count_tar_suffix(modules_tar, ".ko")
    for mdir in modules_dirs or []:
        modules_count += _count_dir_suffix(mdir, (".ko",))

    dtbs_count = 0
    if dtbs_tar is not None:
        dtbs_count += _count_tar_suffix(dtbs_tar, ".dtb")
    for ddir in dtbs_dirs or []:
        dtbs_count += _count_dir_suffix(ddir, (".dtb", ".dtbo"), exact_names=("dtb", "dtbo.img"))

    menu_patches = _collect_menu_patches(patch_dir)
    cfg = parse_config(config_file) if config_file is not None else {}
    highlights = summarize_config_highlights(cfg)

    warnings: list[str] = []
    boot_budget: dict[str, Any] = {}
    if image_size_bytes > 0 and boot_limit_bytes > 0:
        pct = round((image_size_bytes * 100.0) / boot_limit_bytes, 1)
        within_budget = image_size_bytes <= boot_limit_bytes
        boot_budget = {
            "partition_limit_bytes": boot_limit_bytes,
            "image_percent": pct,
            "within_budget": within_budget,
        }
        img_mib = image_size_bytes / (1024 * 1024)
        lim_mib = boot_limit_bytes / (1024 * 1024)
        if not within_budget:
            warnings.append(
                f"Kernel image ({img_mib:.2f} MiB) exceeds boot partition limit ({lim_mib:.0f} MiB)"
            )
        elif image_warn_bytes > 0 and image_size_bytes > image_warn_bytes:
            warnings.append(
                f"Kernel image ({img_mib:.2f} MiB) is unusually large (> {image_warn_bytes / (1024 * 1024):.0f} MiB)"
            )

    if highlights:
        if highlights.get("susfs") == "y" and highlights.get("ksu") not in {"y", "m"}:
            warnings.append("CONFIG_KSU_SUSFS=y is enabled without CONFIG_KSU")

    parts: list[str] = []
    if image_size_bytes > 0:
        label = "Image" if image_name == "Image_stock" else (image_name or "Image")
        parts.append(f"{label} {image_size_bytes / (1024 * 1024):.2f} MiB")
    if menu_patches:
        total_patch_bytes = sum(int(item["size_bytes"]) for item in menu_patches)
        if total_patch_bytes >= 1024 * 1024:
            patch_size_str = f"{total_patch_bytes / (1024 * 1024):.2f} MiB"
        else:
            patch_size_str = f"{max(1, round(total_patch_bytes / 1024))} KiB"
        parts.append(f"{len(menu_patches)} menu diff(s) ({patch_size_str})")
    if modules_count > 0:
        parts.append(f"{modules_count} .ko")
    if dtbs_count > 0:
        parts.append(f"{dtbs_count} dtb")
    if highlights:
        if highlights.get("lto") and highlights["lto"] != "unknown":
            parts.append(f"LTO={highlights['lto']}")
        if highlights.get("cfi") == "y":
            parts.append("CFI=y")
        if not menu_patches:
            if highlights.get("ksu") in {"y", "m"}:
                parts.append(f"KSU={highlights['ksu']}")
            if highlights.get("susfs") == "y":
                parts.append("SUSFS=y")
        if highlights.get("nomount") == "y":
            parts.append("NoMount=y")
        if "ntsync" in (highlights.get("features") or []):
            parts.append("NTSYNC=y")
        if "mglru" in (highlights.get("features") or []):
            parts.append("MGLRU=y")
        if highlights.get("tcp_cong"):
            parts.append(f"TCP={highlights['tcp_cong']}")

    return {
        "schema_version": 1,
        "image_name": image_name,
        "image_size_bytes": image_size_bytes,
        "boot_budget": boot_budget,
        "modules_count": modules_count,
        "dtbs_count": dtbs_count,
        "menu_patches": menu_patches,
        "config": highlights,
        "warnings": warnings,
        "summary": " · ".join(parts),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-file", type=Path, default=None, help="Path to final kernel .config")
    parser.add_argument("--image", type=Path, default=None, help="Path to built kernel Image")
    parser.add_argument("--modules-tar", type=Path, default=None, help="Optional modules.tar.gz path")
    parser.add_argument("--modules-dir", type=Path, action="append", default=[], help="Optional directory containing .ko files")
    parser.add_argument("--dtbs-tar", type=Path, default=None, help="Optional dtbs.tar.gz path")
    parser.add_argument("--dtbs-dir", type=Path, action="append", default=[], help="Optional directory containing .dtb/.dtbo files")
    parser.add_argument("--patch-dir", type=Path, default=None, help="Optional bs_patches directory holding menu *.p files")
    parser.add_argument(
        "--boot-limit-mb",
        type=int,
        default=DEFAULT_BOOT_PARTITION_LIMIT_BYTES // (1024 * 1024),
        help="Boot partition size limit in MiB for budget check (default: 192)",
    )
    parser.add_argument("--output", required=True, type=Path, help="Output JSON file path")
    args = parser.parse_args(argv)

    audit = build_kernel_audit(
        config_file=args.config_file,
        image_path=args.image,
        modules_tar=args.modules_tar,
        modules_dirs=args.modules_dir,
        dtbs_tar=args.dtbs_tar,
        dtbs_dirs=args.dtbs_dir,
        patch_dir=args.patch_dir,
        boot_limit_bytes=max(1, args.boot_limit_mb) * 1024 * 1024,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(audit, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if audit["summary"]:
        print(f"Kernel audit: {audit['summary']}")
    for warn in audit.get("warnings") or []:
        print(f"::warning::Kernel audit: {warn}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
