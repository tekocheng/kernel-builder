#!/usr/bin/env python3
"""Resolve a prior build's reproduce.json (from a release tag or run ID) and dispatch it."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shlex
import subprocess
import sys
import urllib.error
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS_DIR = ROOT / ".github" / "workflows"
RUN_URL_RE = re.compile(r"/actions/runs/([0-9]+)")

try:
    from scripts.diff_release_audit import parse_reproduce_marker
    from scripts.gh_http import github_headers, http_get_bytes, http_get_json
    from scripts.validate import section_inputs, workflow_choice_options
except ImportError:  # pragma: no cover - direct script invocation
    sys.path.insert(0, str(ROOT))
    from scripts.diff_release_audit import parse_reproduce_marker
    from scripts.gh_http import github_headers, http_get_bytes, http_get_json
    from scripts.validate import section_inputs, workflow_choice_options


def _github_headers(token: str = "") -> dict[str, str]:
    return github_headers(token, user_agent="kernel-builder-reproduce")


def _http_get_bytes(url: str, *, headers: dict[str, str] | None = None, timeout: int = 30) -> bytes:
    return http_get_bytes(
        url,
        headers=headers,
        timeout=timeout,
        user_agent="kernel-builder-reproduce",
    )


def _http_get_json(url: str, *, token: str = "", getter: Callable[..., bytes] = _http_get_bytes) -> Any:
    return http_get_json(
        url,
        token=token,
        user_agent="kernel-builder-reproduce",
        getter=getter,
    )


def load_from_release_tag(
    repository: str,
    release_tag: str,
    *,
    token: str = "",
    getter: Callable[..., bytes] = _http_get_bytes,
) -> tuple[list[dict[str, Any]], str]:
    """Return (reproduce_items, fallback_run_id) for a release tag (including drafts)."""
    url = f"https://api.github.com/repos/{repository}/releases?per_page=50"
    releases = _http_get_json(url, token=token, getter=getter)
    if not isinstance(releases, list):
        raise SystemExit(f"Unexpected GitHub releases response for {repository}")

    matched = next(
        (rel for rel in releases if isinstance(rel, dict) and str(rel.get("tag_name") or "") == release_tag),
        None,
    )
    if matched is None:
        # Older published releases beyond the latest 50 can still be fetched directly by tag.
        tag_url = f"https://api.github.com/repos/{repository}/releases/tags/{urllib.parse.quote(release_tag, safe='')}"
        try:
            direct = _http_get_json(tag_url, token=token, getter=getter)
            if isinstance(direct, dict) and str(direct.get("tag_name") or "") == release_tag:
                matched = direct
        except (urllib.error.URLError, json.JSONDecodeError, OSError):
            matched = None
    if matched is None:
        raise SystemExit(f"Release tag '{release_tag}' not found in {repository}")

    body = str(matched.get("body") or "")
    marker = parse_reproduce_marker(body)
    if marker and marker.get("items"):
        return list(marker["items"]), ""

    m_run = RUN_URL_RE.search(body)
    if m_run:
        return [], m_run.group(1)

    raise SystemExit(
        f"Release '{release_tag}' has no embedded reproduce marker or workflow run link. "
        "Provide run_id directly instead."
    )


def load_from_run_id(
    repository: str,
    run_id: str,
    *,
    token: str = "",
    getter: Callable[..., bytes] = _http_get_bytes,
) -> list[dict[str, Any]]:
    """Download reproduce.json from a workflow run's artifacts."""
    if not re.fullmatch(r"[0-9]+", run_id):
        raise SystemExit(f"Invalid run_id '{run_id}': expected digits only")
    url = f"https://api.github.com/repos/{repository}/actions/runs/{run_id}/artifacts?per_page=30"
    payload = _http_get_json(url, token=token, getter=getter)
    artifacts = payload.get("artifacts") if isinstance(payload, dict) else None
    if not isinstance(artifacts, list) or not artifacts:
        raise SystemExit(f"No artifacts found for workflow run {run_id}")

    items: list[dict[str, Any]] = []
    for art in sorted(artifacts, key=lambda a: str(a.get("name") or "") if isinstance(a, dict) else ""):
        if not isinstance(art, dict) or art.get("expired"):
            continue
        dl_url = str(art.get("archive_download_url") or "")
        if not dl_url:
            continue
        fetch_bytes = getter or _http_get_bytes
        blob = fetch_bytes(dl_url, headers=_github_headers(token))
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            for member in zf.infolist():
                if Path(member.filename).name != "reproduce.json":
                    continue
                if member.file_size > 1024 * 1024:
                    continue
                data = json.loads(zf.read(member).decode("utf-8", errors="replace"))
                if isinstance(data, dict) and data.get("workflow") and isinstance(data.get("inputs"), dict):
                    items.append(
                        {
                            "workflow": str(data["workflow"]),
                            "inputs": {str(k): str(v) for k, v in data["inputs"].items() if str(v) != ""},
                        }
                    )
    if not items:
        raise SystemExit(f"No reproduce.json found in active artifacts for run {run_id}")
    return items


def _load_manager_maps() -> tuple[dict[str, str], dict[str, str]]:
    mgr_path = ROOT / "config" / "managers.json"
    if not mgr_path.is_file():
        return (
            {
                "kernelsu": "build_kernelsu",
                "kernelsu-next": "build_kernelsu_next",
                "sukisu-nova": "build_sukisu_nova",
                "bakasu": "build_bakasu",
            },
            {
                "ksu": "kernelsu",
                "ksunext": "kernelsu-next",
                "next": "kernelsu-next",
                "sukisu": "sukisu-nova",
                "suki": "sukisu-nova",
                "nova": "sukisu-nova",
                "baka": "bakasu",
            },
        )
    data = json.loads(mgr_path.read_text(encoding="utf-8"))
    cb_map: dict[str, str] = {}
    aliases: dict[str, str] = {}
    for key, entry in data.items():
        if key == "none":
            continue
        cb_map[key] = f"build_{key.replace('-', '_')}"
        for alias in entry.get("aliases") or []:
            aliases[str(alias).strip().lower()] = key
    return cb_map, aliases


MGR_CHECKBOX_MAP, MGR_ALIASES = _load_manager_maps()


def resolve_workflow_target(
    workflow: str,
    raw_inputs: dict[str, str],
) -> tuple[str, dict[str, str], list[str]]:
    """Map retired workflow filenames and legacy single-manager AOSPA specs to current workflows."""
    target = str(workflow or "").strip()
    inputs = dict(raw_inputs)
    notices: list[str] = []

    if target == "build-advanced.yml":
        src = str(inputs.get("kernel_source") or "").strip().lower()
        if src == "aospa-shadedark":
            target = "build-aospa.yml"
            inputs.pop("kernel_source", None)
            inputs.pop("uname_style", None)
            inputs.pop("uname_run_id", None)
            notices.append("Mapped legacy workflow 'build-advanced.yml' (aospa-shadedark) -> 'build-aospa.yml'")
        else:
            target = "build-aosp.yml"
            inputs.pop("uname_style", None)
            notices.append("Mapped legacy workflow 'build-advanced.yml' -> 'build-aosp.yml'")

    if target == "build-aospa.yml" and "manager" in inputs and not any(cb in inputs for cb in MGR_CHECKBOX_MAP.values()):
        legacy_mgr = str(inputs.pop("manager") or "").strip().lower()
        legacy_mgr = MGR_ALIASES.get(legacy_mgr, legacy_mgr)
        if legacy_mgr in MGR_CHECKBOX_MAP:
            for mk, cb in MGR_CHECKBOX_MAP.items():
                inputs[cb] = "true" if mk == legacy_mgr else "false"
            notices.append(f"Converted legacy build-aospa.yml manager='{legacy_mgr}' to checkbox inputs")
        else:
            inputs["manager"] = legacy_mgr

    return target, inputs, notices


def filter_and_apply_overrides(
    workflow: str,
    raw_inputs: dict[str, str],
    *,
    override_manager: str = "",
    override_susfs: str = "",
    override_extra_kconfig: str = "",
    workflows_dir: Path = WORKFLOWS_DIR,
) -> tuple[dict[str, str], list[str]]:
    """Validate target workflow inputs, apply optional overrides, and drop unknown keys."""
    workflow, normalized_raw, warnings = resolve_workflow_target(workflow, raw_inputs)
    if "/" in workflow or "\\" in workflow or not workflow.endswith(".yml"):
        raise SystemExit(f"Refusing invalid workflow filename: {workflow}")
    wf_path = workflows_dir / workflow
    if not wf_path.is_file():
        raise SystemExit(f"Target workflow not found: {wf_path}")

    wf_text = wf_path.read_text(encoding="utf-8")
    allowed = set(section_inputs(wf_text, "workflow_dispatch", workflow))
    resolved: dict[str, str] = {}

    for key, val in normalized_raw.items():
        if key in allowed:
            resolved[key] = str(val)
        else:
            warnings.append(f"Dropped undeclared input '{key}' for {workflow}")

    if override_manager:
        raw_tokens = [t.strip().lower() for t in re.split(r"[,\s]+", override_manager) if t.strip()]
        normalized = [MGR_ALIASES.get(t, t) for t in raw_tokens]
        if "manager" in allowed:
            resolved["manager"] = normalized[0] if normalized else override_manager
            resolved.pop("manager_ref", None)
        elif any(cb in allowed for cb in MGR_CHECKBOX_MAP.values()):
            picked = set(MGR_CHECKBOX_MAP.keys()) if "all" in normalized else set(normalized)
            if "none" in picked:
                raise SystemExit(f"Invalid value 'none' for {workflow} manager checkboxes; pick at least one root manager")
            unknown_mgrs = sorted(m for m in picked if m not in MGR_CHECKBOX_MAP)
            if unknown_mgrs:
                warnings.append(f"Unknown override_manager key(s) ignored: {', '.join(unknown_mgrs)}")
            for mk, cb in MGR_CHECKBOX_MAP.items():
                if cb in allowed:
                    resolved[cb] = "true" if mk in picked else "false"
            resolved.pop("manager_ref", None)
        else:
            warnings.append(f"Ignored override_manager='{override_manager}' ({workflow} has no manager input)")

    if override_susfs:
        if "susfs" in allowed:
            resolved["susfs"] = override_susfs
            resolved.pop("susfs_ref", None)
            if resolved.pop("manager_ref", None):
                warnings.append("Cleared pinned manager_ref because override_susfs changed the SUSFS mode")
            ksu_repo = str(resolved.get("ksu_repo") or "").strip().lower()
            if workflow == "build-pzqqt.yml" and (not ksu_repo or ksu_repo == "tiann/kernelsu"):
                if resolved.pop("ksu_ref", None):
                    warnings.append("Cleared pinned ksu_ref because override_susfs changed the SUSFS mode")
        else:
            warnings.append(f"Ignored override_susfs='{override_susfs}' ({workflow} has no susfs input)")

    if override_extra_kconfig:
        if "extra_kconfig" in allowed:
            resolved["extra_kconfig"] = override_extra_kconfig
        else:
            warnings.append(f"Ignored override_extra_kconfig ({workflow} has no extra_kconfig input)")

    for key, val in resolved.items():
        if not val:
            continue
        choices = workflow_choice_options(wf_text, key)
        if choices and val not in choices:
            raise SystemExit(
                f"Invalid value '{val}' for {workflow} choice input '{key}'. Allowed: {', '.join(choices)}"
            )

    return resolved, warnings


def build_dispatch_command(workflow: str, inputs: dict[str, str], *, ref: str = "") -> list[str]:
    cmd = ["gh", "workflow", "run", workflow]
    if ref:
        cmd.extend(["--ref", ref])
    for key in sorted(inputs):
        val = str(inputs[key])
        if val != "":
            cmd.extend(["-f", f"{key}={val}"])
    return cmd


def render_summary(
    *,
    source_label: str,
    workflow: str,
    inputs: dict[str, str],
    warnings: list[str],
    dry_run: bool,
    cmd: list[str],
) -> str:
    mode = "Dry-Run Preview (not dispatched)" if dry_run else "Dispatched Rebuild"
    lines = [
        f"## Reproduce Build — {mode}",
        "",
        f"- **Origin**: {source_label}",
        f"- **Target Workflow**: `{workflow}`",
        "",
        "| Input | Value |",
        "| --- | --- |",
    ]
    for key in sorted(inputs):
        val = str(inputs[key]).replace("|", "\\|")
        lines.append(f"| `{key}` | `{val}` |")
    if warnings:
        lines.extend(["", "**Notices:**"])
        for w in warnings:
            lines.append(f"- {w}")
    lines.extend(["", "```bash", shlex.join(cmd), "```", ""])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, help="GitHub repository (owner/repo)")
    parser.add_argument("--release-tag", default="", help="GitHub Release tag to reproduce")
    parser.add_argument("--run-id", default="", help="GitHub Actions workflow run ID to reproduce")
    parser.add_argument("--reproduce-file", type=Path, default=None, help="Local reproduce.json path (testing)")
    parser.add_argument("--artifact-index", type=int, default=1, help="1-based index on multi-ZIP releases")
    parser.add_argument("--override-manager", default="", help="Optional manager/managers override")
    parser.add_argument("--override-susfs", default="", help="Optional susfs channel override")
    parser.add_argument("--override-extra-kconfig", default="", help="Optional extra_kconfig override")
    parser.add_argument("--ref", default="", help="Optional git branch/ref to dispatch workflow on")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved command without dispatching")
    parser.add_argument("--step-summary", type=Path, default=None, help="Optional GITHUB_STEP_SUMMARY path")
    args = parser.parse_args(argv)

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    items: list[dict[str, Any]] = []
    source_label = ""

    if args.reproduce_file is not None:
        data = json.loads(args.reproduce_file.read_text(encoding="utf-8"))
        items = [{"workflow": str(data["workflow"]), "inputs": dict(data.get("inputs") or {})}]
        source_label = f"file `{args.reproduce_file.name}`"
    elif args.release_tag.strip():
        tag = args.release_tag.strip()
        items, fallback_run_id = load_from_release_tag(args.repository, tag, token=token)
        source_label = f"release `{tag}`"
        if not items and fallback_run_id:
            items = load_from_run_id(args.repository, fallback_run_id, token=token)
            source_label = f"release `{tag}` (via run `{fallback_run_id}`)"
    elif args.run_id.strip():
        rid = args.run_id.strip()
        items = load_from_run_id(args.repository, rid, token=token)
        source_label = f"workflow run `{rid}`"
    else:
        raise SystemExit("Specify either --release-tag or --run-id")

    idx = max(1, args.artifact_index) - 1
    if idx >= len(items):
        raise SystemExit(f"artifact_index={args.artifact_index} is out of range (found {len(items)} reproduce item(s))")

    chosen = items[idx]
    workflow, raw_in, legacy_notices = resolve_workflow_target(str(chosen["workflow"]), dict(chosen.get("inputs") or {}))
    resolved_inputs, warnings = filter_and_apply_overrides(
        workflow,
        raw_in,
        override_manager=args.override_manager.strip(),
        override_susfs=args.override_susfs.strip(),
        override_extra_kconfig=args.override_extra_kconfig.strip(),
    )
    warnings = [*legacy_notices, *warnings]
    cmd = build_dispatch_command(workflow, resolved_inputs, ref=args.ref.strip())
    summary_md = render_summary(
        source_label=source_label,
        workflow=workflow,
        inputs=resolved_inputs,
        warnings=warnings,
        dry_run=args.dry_run,
        cmd=cmd,
    )
    if args.step_summary is not None:
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(summary_md)

    print(f"Resolved reproduce target: {workflow} ({len(resolved_inputs)} inputs)")
    for w in warnings:
        print(f"::warning::{w}")

    if args.dry_run:
        print("Dry-run command:", shlex.join(cmd))
        return 0

    subprocess.run(cmd, check=True)
    print(f"Dispatched {workflow} successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
