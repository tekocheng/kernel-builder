#!/usr/bin/env python3
"""Fast pre-flight guard for extra_kconfig, local/optional patches, and SUSFS compatibility.

Runs in seconds using blobless sparse git checkouts (or against a local ``--kernel-dir``)
so broken Kconfig directives, drifted local patches, or conflicting SUSFS hunks fail fast
before spending 20-30 minutes downloading toolchains and compiling a kernel.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import apply_extra_kconfig  # noqa: E402
import apply_optional_patches  # noqa: E402
import apply_susfs_compat as susfs_compat  # noqa: E402
import check_patch_conflicts as cpc  # noqa: E402
import gh_http  # noqa: E402
import proof_susfs_pr  # noqa: E402
import susfs_autofix as sa  # noqa: E402

SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._/+:-]{1,128}$")


def _load_device_env(device: str, root: Path = ROOT) -> dict[str, str]:
    dev_dir = root / "config" / "devices"
    candidates = [dev_dir / f"{device}.env", dev_dir / f"{device}.conf"]
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        raise ValueError(f"Unknown device '{device}' (no config/devices/{device}.env or .conf)")
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in {'"', "'"}:
            v = v[1:-1]
        values[k.strip()] = v
    return values


def _resolve_susfs_branch(source_key: str, sources_cfg: dict[str, Any], device_env: dict[str, str]) -> str:
    entry = sources_cfg.get(source_key, {}) if isinstance(sources_cfg, dict) else {}
    return str(entry.get("susfs_branch") or device_env.get("SUSFS_BRANCH") or "gki-android12-5.10").strip()


def _resolve_susfs_spec(
    patch_cfg: dict[str, Any],
    susfs_channel: str,
    susfs_branch: str,
) -> tuple[str, str, str]:
    susfs_obj = patch_cfg.get("susfs", {})
    repo_url = str(susfs_obj.get("repo") or "").strip()
    channels = susfs_obj.get("channels", {})
    if susfs_channel not in channels:
        raise ValueError(f"Unknown SUSFS channel '{susfs_channel}' (available: {', '.join(sorted(channels))})")
    ch = channels[susfs_channel]
    refs_map = ch.get("refs") or {}
    ref = str(refs_map.get(susfs_branch) or ch.get("ref") or "").strip()
    branch = str(ch.get("branch") or susfs_branch).strip()
    return repo_url, branch, ref


def _collect_local_patches(patches_dir: Path, source_key: str) -> list[Path]:
    result: list[Path] = []
    for sub in ("common", source_key):
        d = patches_dir / sub
        if d.is_dir():
            result.extend(sorted(p for p in d.glob("*.patch") if p.is_file()))
    return result


def _check_susfs_on_dir(
    repo_dir: Path,
    kernel_patch: Path,
    *,
    ref_label: str,
    strict_git_apply: bool = False,
) -> dict[str, str]:
    makefile = repo_dir / "fs" / "Makefile"
    if makefile.is_file() and "susfs.o" in makefile.read_text(encoding="utf-8", errors="replace"):
        return {
            "status": "builtin",
            "ref": ref_label,
            "detail": "kernel tree already references susfs.o",
        }
    ok_patch, _, adapted = sa.evaluate_patch(repo_dir, kernel_patch, strict_git_apply=strict_git_apply)
    if ok_patch and not adapted:
        return {"status": "clean", "ref": ref_label, "detail": "SUSFS patch applies cleanly"}
    if ok_patch and adapted:
        return {
            "status": "adapted",
            "ref": ref_label,
            "detail": f"SUSFS compat v2 adapted {', '.join(adapted[:4])}",
        }
    chk = susfs_compat.git_apply_check(repo_dir, kernel_patch)
    first_err = " | ".join(ln.strip() for ln in (chk.stderr or chk.stdout or "conflict").splitlines()[:2])
    return {"status": "conflict", "ref": ref_label, "detail": first_err[:180]}


def run_preflight(
    *,
    device: str = "marble",
    source_key: str = "evolutionx",
    source_ref: str = "",
    susfs: str = "latest",
    extra_kconfig: str = "",
    root: Path = ROOT,
    patches_dir: Path | None = None,
    sources_json: Path | None = None,
    patch_json: Path | None = None,
    optional_registry: Path | None = None,
    presets_file: Path | None = None,
    kernel_dir: Path | None = None,
    susfs_patch_file: Path | None = None,
    strict_susfs: bool = False,
) -> dict[str, Any]:
    """Execute pre-flight validation and return a structured report dictionary."""
    patches_root = patches_dir or (root / "patches")
    sources_path = sources_json or (root / "config" / "sources.json")
    patch_path = patch_json or (root / "config" / "patch.json")
    opt_path = optional_registry or (root / "config" / "optional-patches.json")
    presets_path = presets_file or (root / "config" / "kconfig-presets.json")

    report: dict[str, Any] = {
        "ok": True,
        "device": device,
        "source": source_key,
        "ref": source_ref or "",
        "head": "",
        "susfs": susfs,
        "kconfig": {
            "status": "skipped",
            "raw": extra_kconfig.strip(),
            "normalized": "",
            "directives": [],
            "optional_patches": [],
            "detail": "none requested",
        },
        "patches": [],
        "susfs_result": {"status": "skipped", "ref": "", "detail": "SUSFS disabled"},
        "errors": [],
        "warnings": [],
    }

    # 1. Validate source_ref format if provided.
    clean_ref = source_ref.strip()
    if clean_ref and not SAFE_REF_RE.fullmatch(clean_ref):
        report["ok"] = False
        report["errors"].append(f"Invalid source_ref format: {clean_ref!r}")
        return report

    # 2. Validate device config & sources.json.
    try:
        device_env = _load_device_env(device, root=root)
    except ValueError as exc:
        report["ok"] = False
        report["errors"].append(str(exc))
        return report

    try:
        sources_cfg = json.loads(sources_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        report["ok"] = False
        report["errors"].append(f"Failed to read {sources_path}: {exc}")
        return report

    if source_key not in sources_cfg and source_key not in cpc.PZQQT_TARGETS:
        report["ok"] = False
        report["errors"].append(f"Unknown kernel source '{source_key}'")
        return report

    # 3. Validate extra_kconfig presets & directives, and detect triggered optional patches.
    directives: list[tuple[str, str]] = []
    triggered_opt: dict[str, dict[str, Any]] = {}
    if extra_kconfig.strip():
        try:
            directives = apply_extra_kconfig.parse_extra_kconfig(extra_kconfig, presets_file=presets_path)
            normalized = apply_extra_kconfig.normalize_spec(extra_kconfig, presets_file=presets_path)
            report["kconfig"].update(
                {
                    "status": "ok",
                    "normalized": normalized,
                    "directives": [f"CONFIG_{sym}={val}" for sym, val in directives],
                    "detail": f"{len(directives)} valid directive(s)",
                }
            )
        except apply_extra_kconfig.ExtraKconfigError as exc:
            report["ok"] = False
            report["kconfig"]["status"] = "error"
            report["kconfig"]["detail"] = str(exc)
            report["errors"].append(f"extra_kconfig: {exc}")

    if directives and opt_path.is_file():
        try:
            opt_registry = apply_optional_patches.load_optional_patches(opt_path, root=root, check_files=True)
            for key, entry in apply_optional_patches.matching_optional_patches(directives, opt_registry):
                triggered_opt[key] = entry
            report["kconfig"]["optional_patches"] = sorted(triggered_opt.keys())
        except apply_optional_patches.OptionalPatchError as exc:
            report["ok"] = False
            report["errors"].append(f"optional patch registry: {exc}")

    # 4. Discover local patches & prepare optional SUSFS check.
    local_patches = _collect_local_patches(patches_root, source_key)
    want_susfs = susfs.strip().lower() not in {"", "none", "off", "false", "0"}

    if not local_patches and not triggered_opt and not want_susfs:
        return report

    with tempfile.TemporaryDirectory(prefix="kb-preflight-") as tmp:
        tmp_path = Path(tmp)
        resolved_susfs_patch: Path | None = susfs_patch_file
        susfs_ref_label = ""

        if want_susfs and resolved_susfs_patch is None:
            try:
                patch_cfg = json.loads(patch_path.read_text(encoding="utf-8"))
                susfs_branch = _resolve_susfs_branch(source_key, sources_cfg, device_env)
                susfs_repo, target_branch, pinned_ref = _resolve_susfs_spec(patch_cfg, susfs.strip().lower(), susfs_branch)
                susfs_dir = tmp_path / "susfs"
                ok_susfs, susfs_sha, susfs_err = proof_susfs_pr._clone_susfs_commit(
                    susfs_repo, target_branch, pinned_ref, susfs_dir
                )
                if not ok_susfs:
                    report["ok"] = False
                    report["susfs_result"] = {
                        "status": "error",
                        "ref": pinned_ref or target_branch,
                        "detail": (susfs_err or "SUSFS clone failed")[:180],
                    }
                    report["errors"].append(f"SUSFS clone failed: {report['susfs_result']['detail']}")
                else:
                    susfs_ref_label = f"{target_branch}@{susfs_sha[:12]}"
                    kp = susfs_dir / "kernel_patches" / f"50_add_susfs_in_{target_branch}.patch"
                    if not kp.is_file():
                        candidates = sorted((susfs_dir / "kernel_patches").glob("50_add_susfs_in_*.patch"))
                        kp = candidates[0] if candidates else kp
                    if kp.is_file():
                        resolved_susfs_patch = kp
                    else:
                        report["ok"] = False
                        report["susfs_result"] = {
                            "status": "error",
                            "ref": susfs_ref_label,
                            "detail": "50_add_susfs_in_*.patch not found in SUSFS repo",
                        }
                        report["errors"].append(report["susfs_result"]["detail"])
            except Exception as exc:  # noqa: BLE001
                report["ok"] = False
                report["susfs_result"] = {"status": "error", "ref": susfs, "detail": str(exc)[:180]}
                report["errors"].append(f"SUSFS setup error: {exc}")

        # 5. Prepare target kernel tree (reuse provided --kernel-dir or sparse-clone upstream).
        target_repo_dir: Path | None = None
        if kernel_dir is not None:
            target_repo_dir = kernel_dir
            head_proc = subprocess.run(
                ["git", "-C", str(target_repo_dir), "rev-parse", "--short=12", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
            )
            report["head"] = head_proc.stdout.strip() or "local"
            if not report["ref"]:
                report["ref"] = "local"
        else:
            sparse_paths = set(cpc._extract_patch_paths(local_patches, triggered_opt, root=root))
            if resolved_susfs_patch is not None and resolved_susfs_patch.is_file():
                sparse_paths.update(
                    proof_susfs_pr._extract_paths_from_patch_text(
                        resolved_susfs_patch.read_text(encoding="utf-8", errors="replace")
                    )
                )
                sparse_paths.add("fs/Makefile")

            try:
                repo_url, default_ref = cpc.source_repo_and_ref(source_key, sources_cfg, work_dir=tmp_path)
                effective_ref = clean_ref or default_ref
                report["ref"] = effective_ref
            except Exception as exc:  # noqa: BLE001
                report["ok"] = False
                report["errors"].append(f"Source resolve failed for '{source_key}': {exc}")
                return report

            clone_dir = tmp_path / f"kernel-{source_key}"
            ok_clone, clone_err = cpc._shallow_clone(
                repo_url,
                effective_ref,
                clone_dir,
                sparse_paths=sorted(sparse_paths) or None,
            )
            if not ok_clone:
                report["ok"] = False
                report["errors"].append(f"Kernel sparse clone failed ({effective_ref}): {clone_err[:200]}")
                return report
            target_repo_dir = clone_dir
            report["head"] = sa._git_head(clone_dir)[:12]

        # 6. Check local patches (common + source) and triggered optional patches.
        if local_patches:
            patch_results = cpc.check_patches_on_repo(target_repo_dir, local_patches, patches_root=patches_root)
            report["patches"].extend(patch_results)
        if triggered_opt:
            opt_results = cpc.check_optional_patches_on_repo(target_repo_dir, triggered_opt, root=root)
            report["patches"].extend(opt_results)

        for item in report["patches"]:
            if item["status"] in {"conflict", "error"}:
                report["ok"] = False
                report["errors"].append(f"Patch {item['patch']}: {item['detail']}")

        # 7. Check SUSFS kernel patch on the clean tree.
        if want_susfs and resolved_susfs_patch is not None and resolved_susfs_patch.is_file():
            susfs_res = _check_susfs_on_dir(
                target_repo_dir,
                resolved_susfs_patch,
                ref_label=susfs_ref_label or resolved_susfs_patch.name,
                strict_git_apply=strict_susfs,
            )
            report["susfs_result"] = susfs_res
            if susfs_res["status"] in {"conflict", "error"}:
                report["ok"] = False
                report["errors"].append(f"SUSFS ({susfs_res['ref']}): {susfs_res['detail']}")
            elif susfs_res["status"] == "adapted":
                report["warnings"].append(f"SUSFS required compat v2 adaptation: {susfs_res['detail']}")

    return report


def render_markdown(report: dict[str, Any]) -> str:
    status_label = "PASS" if report.get("ok") else "CONFLICT / FAILED"
    lines = [
        f"### Pre-Flight Conflict Guard — **{status_label}**",
        "",
        f"- **Device**: `{report['device']}`",
        f"- **Source**: `{report['source']}` (`{report.get('ref') or 'default'}` @ `{report.get('head') or 'n/a'}`)",
        f"- **SUSFS**: `{report['susfs']}` → **{str(report['susfs_result']['status']).upper()}** ({report['susfs_result']['detail']})",
        f"- **Extra Kconfig**: **{str(report['kconfig']['status']).upper()}** ({report['kconfig']['detail']})",
        "",
    ]

    patches = report.get("patches") or []
    if patches:
        lines.extend(["| Patch | Status | Detail |", "| --- | --- | --- |"])
        for item in patches:
            st = str(item.get("status", "")).upper()
            detail = str(item.get("detail", "")).replace("|", "\\|")
            lines.append(f"| `{item.get('patch', '')}` | **{st}** | {detail} |")
        lines.append("")

    if report.get("warnings"):
        lines.append("**Warnings:**")
        for w in report["warnings"]:
            lines.append(f"- {w}")
        lines.append("")

    if report.get("errors"):
        lines.append("**Blocking issues:**")
        for err in report["errors"]:
            lines.append(f"- {err}")
        lines.append("")

    return "\n".join(lines)


def render_telegram_html(report: dict[str, Any], *, run_url: str = "") -> str:
    icon = "PASS" if report.get("ok") else "BLOCKED"
    lines = [
        f"<b>Pre-Flight Conflict Guard: {icon}</b>",
        f"Target: <code>{html.escape(str(report['device']))}</code> / <code>{html.escape(str(report['source']))}</code>",
        f"Ref: <code>{html.escape(str(report.get('ref') or 'default'))}</code> (<code>{html.escape(str(report.get('head') or 'n/a'))}</code>)",
        f"Kconfig: <b>{html.escape(str(report['kconfig']['status']).upper())}</b> — {html.escape(str(report['kconfig']['detail']))}",
        f"SUSFS ({html.escape(str(report['susfs']))}): <b>{html.escape(str(report['susfs_result']['status']).upper())}</b> — {html.escape(str(report['susfs_result']['detail']))}",
    ]
    patches = report.get("patches") or []
    if patches:
        conflicts = [p for p in patches if p.get("status") in {"conflict", "error"}]
        lines.append(f"Patches checked: {len(patches)} (conflicts: {len(conflicts)})")
        for p in conflicts[:5]:
            lines.append(f"  - <code>{html.escape(str(p['patch']))}</code>: {html.escape(str(p['detail'])[:120])}")
    if report.get("errors"):
        lines.append("")
        lines.append("<b>Errors:</b>")
        for err in report["errors"][:5]:
            lines.append(f"- {html.escape(str(err)[:160])}")
    if run_url:
        lines.append(f"\nRun: {html.escape(run_url)}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="marble")
    parser.add_argument("--source", required=True, help="Kernel source key from config/sources.json (or bouquet/melt)")
    parser.add_argument("--source-ref", default="", help="Optional branch, tag, or commit SHA override")
    parser.add_argument("--susfs", default="latest", help="SUSFS channel (latest, stable, or none)")
    parser.add_argument("--extra-kconfig", default="", help="Optional extra_kconfig presets or CONFIG_* directives")
    parser.add_argument("--kernel-dir", type=Path, default=None, help="Optional local git kernel tree (skips network clone)")
    parser.add_argument("--susfs-patch", type=Path, default=None, help="Optional local SUSFS patch file (skips SUSFS clone)")
    parser.add_argument("--strict-susfs", action="store_true", help="Fail if SUSFS requires compat v2 adaptation")
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--step-summary", type=Path, default=None)
    parser.add_argument("--github-output", type=Path, default=None)
    parser.add_argument("--notify-telegram", action="store_true", help="Send Telegram alert on conflict/failure")
    parser.add_argument("--notify-always", action="store_true", help="Send Telegram report even when pre-flight passes")
    parser.add_argument("--run-url", default="")
    parser.add_argument("--soft-fail", action="store_true", help="Always exit 0 even when conflicts are detected")
    args = parser.parse_args(argv)

    report = run_preflight(
        device=args.device.strip(),
        source_key=args.source.strip(),
        source_ref=args.source_ref.strip(),
        susfs=args.susfs.strip(),
        extra_kconfig=args.extra_kconfig,
        kernel_dir=args.kernel_dir,
        susfs_patch_file=args.susfs_patch,
        strict_susfs=args.strict_susfs,
    )

    md = render_markdown(report)
    print(md)

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if args.step_summary is not None:
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(md + "\n")

    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"preflight_ok={'true' if report['ok'] else 'false'}\n")
            fh.write(f"conflict_count={len(report['errors'])}\n")

    if (args.notify_telegram and not report["ok"]) or args.notify_always:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_ADMIN_CHAT_ID", "").strip()
        topic_id = os.environ.get("TELEGRAM_TOPIC_ID", "").strip()
        if token and chat_id:
            gh_http.send_telegram_text(
                token,
                chat_id,
                render_telegram_html(report, run_url=args.run_url)[:4000],
                parse_mode="HTML",
                default_topic=topic_id,
                timeout=15,
                label="Pre-Flight Conflict Guard",
            )
        elif token:
            print(
                "::warning::Pre-Flight Telegram alert skipped: TELEGRAM_ADMIN_CHAT_ID is not set "
                "(refusing to fall back to public TELEGRAM_CHAT_ID)"
            )

    if not report["ok"] and not args.soft_fail:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
