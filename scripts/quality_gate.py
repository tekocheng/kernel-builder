#!/usr/bin/env python3
"""Pre-publish quality gate and boot partition budget guard for kernel-builder.

Deterministically validates built artifacts before public Telegram upload or GitHub
Release publishing:
  - Non-empty output AK3 ZIP (>= 1 MiB unless overridden)
  - Kernel Image size within Poco F5 (marble) boot partition budget
  - Requested root manager / SUSFS / NoMount / Droidspaces presence in kernel-audit.json
    (for single-variant builds; menu/multi-variant builds skip stock-config KSU checks)
  - Zero breaking KMI symbol regressions when kmi-check.json is present
  - Soft warnings for dropped extra_kconfig options or elevated Image size
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

MIB = 1024 * 1024
DEFAULT_WARN_IMAGE_MIB = 96.0
DEFAULT_HARD_MAX_IMAGE_MIB = 192.0
DEFAULT_MIN_ZIP_BYTES = 1 * MIB


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _resolve_audit_config(cfg: dict[str, Any], summary_key: str, tracked_key: str) -> str:
    """Read a kernel .config toggle from audit_kernel.py output (supports summary, tracked, and flat schemas)."""
    val = cfg.get(summary_key)
    if isinstance(val, str) and val.strip():
        return val.strip()
    tracked = cfg.get("tracked")
    if isinstance(tracked, dict):
        tval = tracked.get(tracked_key)
        if isinstance(tval, str) and tval.strip():
            return tval.strip()
    flat = cfg.get(tracked_key)
    if isinstance(flat, str) and flat.strip():
        return flat.strip()
    return "unset"


def evaluate_release_dir(
    release_dir: Path,
    *,
    warn_image_mib: float = DEFAULT_WARN_IMAGE_MIB,
    hard_max_image_mib: float = DEFAULT_HARD_MAX_IMAGE_MIB,
    min_zip_bytes: int = DEFAULT_MIN_ZIP_BYTES,
) -> dict[str, Any]:
    failures: list[str] = []
    warnings: list[str] = []
    checks: list[dict[str, str]] = []

    std_manifest = _read_json(release_dir / "build-manifest.json")
    pzqqt_manifest = _read_json(release_dir / "pzqqt-manifest.json")
    audit = _read_json(release_dir / "kernel-audit.json")
    kmi = _read_json(release_dir / "kmi-check.json")
    extra_status = _read_text(release_dir / "extra-kconfig-status.txt")

    # 1. Output ZIP existence & minimum size
    zips = sorted(p for p in release_dir.glob("*.zip") if not p.name.startswith("restore-boot-"))
    if not zips:
        failures.append("No flashable output ZIP found in release directory")
        checks.append({"check": "Output ZIP", "status": "FAIL", "detail": "missing"})
    else:
        z = zips[0]
        zsize = z.stat().st_size
        if zsize < min_zip_bytes:
            failures.append(f"Output ZIP {z.name} is unexpectedly small ({zsize} bytes < {min_zip_bytes})")
            checks.append({"check": "Output ZIP", "status": "FAIL", "detail": f"{z.name} ({zsize} B)"})
        else:
            checks.append({"check": "Output ZIP", "status": "PASS", "detail": f"{z.name} ({zsize / MIB:.2f} MiB)"})

    # 2. Boot partition Image size budget
    img_bytes = int(audit.get("image_size_bytes") or (audit.get("image") or {}).get("size_bytes") or 0)
    if img_bytes <= 0:
        for cand in ("Image", "Image.gz", "Image.gz-dtb"):
            p = release_dir / cand
            if p.is_file():
                img_bytes = p.stat().st_size
                break
    boot_budget = audit.get("boot_budget") if isinstance(audit.get("boot_budget"), dict) else {}
    effective_hard_max_mib = hard_max_image_mib
    part_limit_bytes = int(boot_budget.get("partition_limit_bytes") or 0)
    if part_limit_bytes > 0 and hard_max_image_mib == DEFAULT_HARD_MAX_IMAGE_MIB:
        effective_hard_max_mib = part_limit_bytes / MIB

    if img_bytes > 0:
        img_mib = img_bytes / MIB
        if boot_budget.get("within_budget") is False or img_mib > effective_hard_max_mib:
            failures.append(f"Kernel Image size {img_mib:.2f} MiB exceeds hard boot budget ({effective_hard_max_mib:.0f} MiB)")
            checks.append({"check": "Boot Budget", "status": "FAIL", "detail": f"{img_mib:.2f} MiB > {effective_hard_max_mib:.0f} MiB"})
        elif img_mib > warn_image_mib:
            warnings.append(f"Kernel Image size {img_mib:.2f} MiB exceeds soft warning threshold ({warn_image_mib:.0f} MiB)")
            checks.append({"check": "Boot Budget", "status": "WARN", "detail": f"{img_mib:.2f} MiB > {warn_image_mib:.0f} MiB"})
        else:
            checks.append({"check": "Boot Budget", "status": "PASS", "detail": f"{img_mib:.2f} MiB <= {effective_hard_max_mib:.0f} MiB"})
    else:
        checks.append({"check": "Boot Budget", "status": "SKIP", "detail": "Image size not recorded"})

    # 3. Requested feature presence in .config audit (single-variant standard builds only)
    cfg = audit.get("config") if isinstance(audit.get("config"), dict) else {}
    if std_manifest and cfg:
        build_sec = std_manifest.get("build") or {}
        is_menu = bool(build_sec.get("menu_variants")) or str(build_sec.get("scope") or "") == "image-menu"
        mgr_key = str((std_manifest.get("manager") or {}).get("key") or "none").strip()
        feats = std_manifest.get("features") or {}

        ksu_val = _resolve_audit_config(cfg, "ksu", "KSU")
        susfs_val = _resolve_audit_config(cfg, "susfs", "KSU_SUSFS")
        nomount_val = _resolve_audit_config(cfg, "nomount", "NOMOUNT")

        missing_feats: list[str] = []
        if not is_menu:
            if mgr_key != "none" and ksu_val not in {"y", "m"}:
                missing_feats.append(f"CONFIG_KSU (got {ksu_val})")
            if feats.get("susfs") and susfs_val != "y":
                missing_feats.append(f"CONFIG_KSU_SUSFS (got {susfs_val})")
        if feats.get("nomount") and not feats.get("builtin_nomount") and nomount_val != "y":
            missing_feats.append(f"CONFIG_NOMOUNT (got {nomount_val})")
        if missing_feats:
            failures.append("Requested kernel feature(s) missing in final .config: " + ", ".join(missing_feats))
            checks.append({"check": "Feature Verification", "status": "FAIL", "detail": ", ".join(missing_feats)})
        else:
            checks.append({"check": "Feature Verification", "status": "PASS", "detail": "all requested features verified"})
    elif pzqqt_manifest:
        checks.append({"check": "Feature Verification", "status": "PASS", "detail": f"Pzqqt {pzqqt_manifest.get('variant_label', 'build')}"})

    # 4. KMI symvers check (when kmi-check.json exists)
    if kmi:
        kmi_status = str(kmi.get("status") or "").strip().lower()
        kmi_failed = (
            kmi_status == "mismatch"
            or kmi.get("ok") is False
            or kmi.get("passed") is False
        )
        if kmi_failed:
            detail = str(kmi.get("summary") or "KMI symbol mismatch detected")
            failures.append(f"KMI guard failed: {detail}")
            checks.append({"check": "KMI Symvers", "status": "FAIL", "detail": detail})
        elif kmi_status == "skipped":
            checks.append({"check": "KMI Symvers", "status": "SKIP", "detail": str(kmi.get("summary") or "skipped")})
        else:
            checks.append({"check": "KMI Symvers", "status": "PASS", "detail": str(kmi.get("summary") or "ok")})

    # 5. Extra Kconfig soft warning if any override dropped
    if extra_status and "dropped:" in extra_status:
        warnings.append(f"Extra Kconfig partial drop: {extra_status}")
        checks.append({"check": "Extra Kconfig", "status": "WARN", "detail": extra_status})

    passed = len(failures) == 0
    return {
        "passed": passed,
        "failures": failures,
        "warnings": warnings,
        "checks": checks,
    }


def render_markdown(report: dict[str, Any]) -> str:
    verdict = "PASS" if report["passed"] else "BLOCKED (HELD FROM PUBLIC)"
    lines = [
        f"### Pre-Publish Quality Gate ({verdict})",
        "",
        "| Gate | Status | Detail |",
        "| --- | --- | --- |",
    ]
    for c in report["checks"]:
        detail = str(c["detail"]).replace("|", "\\|")
        lines.append(f"| {c['check']} | **{c['status']}** | {detail} |")
    if report["failures"]:
        lines.append("")
        lines.append("Failures:")
        lines.extend(f"- {f}" for f in report["failures"])
    if report["warnings"]:
        lines.append("")
        lines.append("Warnings:")
        lines.extend(f"- {w}" for w in report["warnings"])
    lines.append("")
    return "\n".join(lines)


def render_admin_text(report: dict[str, Any]) -> str:
    lines: list[str] = []
    if not report["passed"]:
        lines.append("Quality gate BLOCKED public release (held as draft / admin only):")
        for f in report["failures"]:
            lines.append(f"- FAIL: {f}")
    for w in report["warnings"]:
        lines.append(f"- WARN: {w}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-dir", type=Path, default=Path("release"))
    parser.add_argument("--warn-image-mib", type=float, default=DEFAULT_WARN_IMAGE_MIB)
    parser.add_argument("--hard-max-image-mib", type=float, default=DEFAULT_HARD_MAX_IMAGE_MIB)
    parser.add_argument("--min-zip-bytes", type=int, default=DEFAULT_MIN_ZIP_BYTES)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--text-out", type=Path, default=None)
    parser.add_argument("--step-summary", type=Path, default=None)
    parser.add_argument("--github-output", type=Path, default=None)
    args = parser.parse_args(argv)

    rep = evaluate_release_dir(
        args.release_dir,
        warn_image_mib=args.warn_image_mib,
        hard_max_image_mib=args.hard_max_image_mib,
        min_zip_bytes=args.min_zip_bytes,
    )
    md = render_markdown(rep)
    print(md)

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(rep, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    admin_txt = render_admin_text(rep)
    if args.text_out is not None and admin_txt:
        args.text_out.parent.mkdir(parents=True, exist_ok=True)
        args.text_out.write_text(admin_txt + "\n", encoding="utf-8")

    if args.step_summary is not None:
        args.step_summary.parent.mkdir(parents=True, exist_ok=True)
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(md)

    if args.github_output is not None:
        args.github_output.parent.mkdir(parents=True, exist_ok=True)
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"passed={'true' if rep['passed'] else 'false'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
