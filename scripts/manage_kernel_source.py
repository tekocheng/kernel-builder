#!/usr/bin/env python3
"""Add or update a kernel source preset across config/sources.json, workflows, Hub, and Bot.

Probes upstream GitHub repository to detect Linux kernel version (5.10 vs 6.6) from Makefile,
auto-selects matching SUSFS branch and toolchain, verifies defconfig/fragments, checks
companion -modules / -devicetrees repos, and updates all workflow dropdowns cleanly.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import gh_http  # noqa: E402
import manage_root_manager as mrm  # noqa: E402

USER_AGENT = "kernel-builder-add-source/1.0"
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
REF_RE = re.compile(r"^[A-Za-z0-9_.][A-Za-z0-9_./+-]*$")


class SourceToolError(ValueError):
    """Raised on invalid kernel source inputs or failed upstream probe."""


def _default_getter(url: str, *, headers: dict[str, str] | None = None) -> str:
    return gh_http.http_get_text(url, headers=headers, timeout=20, user_agent=USER_AGENT)


def parse_makefile_version(makefile_text: str) -> str:
    ver = ""
    patch = ""
    for line in (makefile_text or "").splitlines()[:40]:
        m_v = re.match(r"^\s*VERSION\s*=\s*(\d+)\s*$", line)
        if m_v:
            ver = m_v.group(1)
        m_p = re.match(r"^\s*PATCHLEVEL\s*=\s*(\d+)\s*$", line)
        if m_p:
            patch = m_p.group(1)
        if ver and patch:
            return f"{ver}.{patch}"
    return ""


def probe_upstream_source(
    *,
    repo: str,
    ref: str,
    modules_repo: str = "",
    modules_ref: str = "",
    dt_repo: str = "",
    dt_ref: str = "",
    token: str = "",
    getter: Callable[..., str] = _default_getter,
) -> dict[str, Any]:
    headers = gh_http.github_headers(token, user_agent=USER_AGENT)
    enc_ref = urllib.parse.quote(ref, safe="")
    try:
        c_data = json.loads(getter(f"https://api.github.com/repos/{repo}/commits/{enc_ref}", headers=headers))
        sha = str(c_data.get("sha") or "")[:12]
        if not sha:
            raise SourceToolError(f"Commit lookup returned empty SHA for {repo}@{ref}")
    except SourceToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise SourceToolError(f"Unable to resolve upstream {repo}@{ref}: {exc}") from exc

    kver = ""
    try:
        mk_text = getter(f"https://raw.githubusercontent.com/{repo}/{enc_ref}/Makefile", headers={"User-Agent": USER_AGENT})
        kver = parse_makefile_version(mk_text)
    except Exception:  # noqa: BLE001
        kver = ""

    defconfig_mode = "gki_fragments"
    defconfig_single = ""
    try:
        getter(f"https://raw.githubusercontent.com/{repo}/{enc_ref}/arch/arm64/configs/gki_defconfig", headers={"User-Agent": USER_AGENT})
        defconfig_mode = "gki_fragments"
    except Exception:  # noqa: BLE001
        try:
            getter(f"https://raw.githubusercontent.com/{repo}/{enc_ref}/arch/arm64/configs/marble_defconfig", headers={"User-Agent": USER_AGENT})
            defconfig_mode = "single"
            defconfig_single = "marble_defconfig"
        except Exception:  # noqa: BLE001
            defconfig_mode = "auto"

    extra: list[dict[str, str]] = []
    probe_pairs = [
        (modules_repo or f"{repo}-modules", modules_ref or ref, "../sm8450-modules", bool(modules_repo)),
        (dt_repo or f"{repo}-devicetrees", dt_ref or ref, "../sm8450-devicetrees", bool(dt_repo)),
    ]
    for cand_repo, cand_ref, dest, required in probe_pairs:
        if not REPO_RE.fullmatch(cand_repo):
            if required:
                raise SourceToolError(f"Invalid companion repo {cand_repo!r}")
            continue
        try:
            enc_c = urllib.parse.quote(cand_ref, safe="")
            cdata = json.loads(getter(f"https://api.github.com/repos/{cand_repo}/commits/{enc_c}", headers=headers))
            if cdata.get("sha"):
                extra.append({"repo": cand_repo, "ref": cand_ref, "dest": dest})
        except Exception as exc:  # noqa: BLE001
            if required:
                raise SourceToolError(f"Companion repo {cand_repo}@{cand_ref} not reachable: {exc}") from exc

    is_66 = kver.startswith("6.6")
    return {
        "sha": sha,
        "kernel_version": kver or "unknown",
        "defconfig_mode": defconfig_mode,
        "defconfig_single": defconfig_single,
        "toolchain": "android-r510928" if is_66 else "android-r596125",
        "susfs_branch": "gki-android15-6.6" if is_66 else "",
        "is_66": is_66,
        "extra": extra,
    }


def _update_bot_worker_sources(worker_path: Path, *, key: str, display: str) -> bool:
    if not worker_path.is_file():
        return False
    text = worker_path.read_text(encoding="utf-8")
    if f'"{key}"' in text and f"{key}:" in text:
        return False
    changed = False
    anchor = '  "crdroid",\n'
    if anchor in text and f'  "{key}",\n' not in text:
        text = text.replace(anchor, anchor + f'  "{key}",\n', 1)
        changed = True
    lbl_anchor = '  crdroid: "crDroid",\n'
    prop = f'"{key}"' if "-" in key else key
    if lbl_anchor in text and f'{prop}: "{display}"' not in text:
        text = text.replace(lbl_anchor, lbl_anchor + f'  {prop}: "{display}",\n', 1)
        changed = True
    if changed:
        worker_path.write_text(text, encoding="utf-8")
    return changed


def add_or_update_source(
    *,
    root: Path,
    key: str,
    display: str,
    rom: str,
    repo: str,
    ref: str,
    toolchain: str = "auto",
    susfs_branch: str = "",
    modules_repo: str = "",
    modules_ref: str = "",
    dt_repo: str = "",
    dt_ref: str = "",
    notes: str = "",
    skip_probe: bool = False,
    token: str = "",
    getter: Callable[..., str] = _default_getter,
) -> dict[str, Any]:
    if not KEY_RE.fullmatch(key) or key in {"custom", "all", "aospa-shadedark"}:
        raise SourceToolError(f"Invalid source key {key!r}")
    if not display.strip() or any(c in display for c in "\r\n\"'"):
        raise SourceToolError(f"Invalid display name: {display!r}")
    if not REPO_RE.fullmatch(repo):
        raise SourceToolError(f"Invalid GitHub repo {repo!r}: expected owner/repo")
    if not REF_RE.fullmatch(ref):
        raise SourceToolError(f"Invalid ref {ref!r}")

    toolchains_path = root / "config" / "toolchains.json"
    toolchains = json.loads(toolchains_path.read_text(encoding="utf-8"))

    probe = (
        {
            "sha": "skipped",
            "kernel_version": "5.10",
            "defconfig_mode": "gki_fragments",
            "defconfig_single": "",
            "toolchain": "android-r596125",
            "susfs_branch": "",
            "is_66": False,
            "extra": [],
        }
        if skip_probe
        else probe_upstream_source(
            repo=repo,
            ref=ref,
            modules_repo=modules_repo,
            modules_ref=modules_ref,
            dt_repo=dt_repo,
            dt_ref=dt_ref,
            token=token,
            getter=getter,
        )
    )

    chosen_tc = probe["toolchain"] if (not toolchain or toolchain == "auto") else toolchain
    if chosen_tc not in toolchains:
        raise SourceToolError(f"Unknown toolchain {chosen_tc!r}; expected one of {', '.join(toolchains)}")
    chosen_susfs = susfs_branch.strip() or str(probe["susfs_branch"])

    entry: dict[str, Any] = {
        "display": display.strip(),
        "rom": rom.strip() or f"{display.strip()} ({probe['kernel_version']})",
        "fetch": "git",
        "repo": repo.strip(),
        "ref": ref.strip(),
        "defconfig_mode": probe["defconfig_mode"],
        "toolchain": chosen_tc,
    }
    if probe["defconfig_mode"] == "single" and probe["defconfig_single"]:
        entry["defconfig"] = probe["defconfig_single"]
    if probe["is_66"] and probe["defconfig_mode"] == "gki_fragments":
        entry["config_fragments"] = [
            "vendor/waipio_perf.config",
            "vendor/xiaomi_GKI.config",
            "vendor/marble_GKI.config",
        ]
        entry["build_user"] = "kleaf"
        entry["build_host"] = "build-host"
    if chosen_susfs:
        entry["susfs_branch"] = chosen_susfs
    if probe["extra"]:
        entry["modules_src"] = "../sm8450-modules/qcom/opensource"
        entry["modules_list"] = "config/techpack-sm8450.txt"
        entry["extra"] = probe["extra"]
    if notes.strip():
        entry["notes"] = notes.strip()

    sources_path = root / "config" / "sources.json"
    sources = json.loads(sources_path.read_text(encoding="utf-8"))
    is_update = key in sources
    sources[key] = entry
    sources_path.write_text(json.dumps(sources, indent=2) + "\n", encoding="utf-8")

    touched = ["config/sources.json"]
    for wf_name in ("build-aosp.yml", "auto-build.yml", "dry-run.yml"):
        wf_path = root / ".github" / "workflows" / wf_name
        if wf_path.is_file():
            new_txt, changed = mrm._insert_yaml_choice(wf_path.read_text(encoding="utf-8"), "kernel_source", key)
            if changed:
                wf_path.write_text(new_txt, encoding="utf-8")
                touched.append(f".github/workflows/{wf_name}")

    if _update_bot_worker_sources(root / "bot" / "worker.js", key=key, display=display.strip()):
        touched.append("bot/worker.js")

    return {
        "action": "updated" if is_update else "added",
        "key": key,
        "display": display.strip(),
        "probe": probe,
        "entry": entry,
        "touched_files": touched,
    }


def render_pr_body(result: dict[str, Any], run_url: str = "") -> str:
    probe = result["probe"]
    entry = result["entry"]
    lines = [
        f"Automated PR to {result['action']} kernel source **`{result['key']}`** ({result['display']}).",
        "",
        "### Upstream Auto-Detection",
        f"- Upstream commit SHA: `{probe.get('sha') or 'n/a'}`",
        f"- Detected Linux version: `{probe.get('kernel_version')}`",
        f"- Defconfig mode: `{entry.get('defconfig_mode')}`",
        f"- Toolchain: `{entry.get('toolchain')}`",
        f"- SUSFS branch: `{entry.get('susfs_branch') or 'gki-android12-5.10 (default)'}`",
        f"- Companion repos detected: `{len(entry.get('extra') or [])}`",
        "",
        "### Files Updated",
        *[f"- `{f}`" for f in result["touched_files"]],
        "",
    ]
    if run_url:
        lines.append(f"Triggered by workflow run: {run_url}")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--key", required=True)
    parser.add_argument("--display", required=True)
    parser.add_argument("--rom", default="")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--toolchain", default="auto")
    parser.add_argument("--susfs-branch", default="")
    parser.add_argument("--modules-repo", default="")
    parser.add_argument("--modules-ref", default="")
    parser.add_argument("--dt-repo", default="")
    parser.add_argument("--dt-ref", default="")
    parser.add_argument("--notes", default="")
    parser.add_argument("--skip-probe", action="store_true")
    parser.add_argument("--pr-body-out", type=Path, default=None)
    parser.add_argument("--files-out", type=Path, default=None)
    parser.add_argument("--run-url", default="")
    args = parser.parse_args(argv)

    try:
        res = add_or_update_source(
            root=args.root.resolve(),
            key=args.key.strip().lower(),
            display=args.display.strip(),
            rom=args.rom.strip(),
            repo=args.repo.strip(),
            ref=args.ref.strip(),
            toolchain=args.toolchain.strip(),
            susfs_branch=args.susfs_branch.strip(),
            modules_repo=args.modules_repo.strip(),
            modules_ref=args.modules_ref.strip(),
            dt_repo=args.dt_repo.strip(),
            dt_ref=args.dt_ref.strip(),
            notes=args.notes,
            skip_probe=args.skip_probe,
            token=gh_http.env_github_token(),
        )
    except SourceToolError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    body = render_pr_body(res, run_url=args.run_url)
    print(body)
    if args.pr_body_out is not None:
        args.pr_body_out.parent.mkdir(parents=True, exist_ok=True)
        args.pr_body_out.write_text(body, encoding="utf-8")
    if args.files_out is not None:
        args.files_out.parent.mkdir(parents=True, exist_ok=True)
        args.files_out.write_text("\n".join(res["touched_files"]) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
