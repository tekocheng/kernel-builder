#!/usr/bin/env python3
"""Check upstream NoMount stable releases (for Auto-PR) and monitor root manager upstream health.

1. Compares ``config/patch.json`` ``nomount.channels.stable.ref`` against the latest
   GitHub release of ``maxsteeel/nomount`` and verifies ``kernel/setup.sh`` passes
   ``bash -n`` before recommending or writing a pin bump.
2. Verifies every configured root manager in ``config/managers.json`` (and optional
   ``config/aospa-lkm.json`` variants): repo/branch reachability via GitHub API and
   ``setup`` script reachability + ``bash -n`` syntax check. Alerts Admin DM if any
   manager upstream breaks, moves URL, or fails syntax validation.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import gh_http  # noqa: E402

USER_AGENT = "kernel-builder-nomount-manager-health/1.0"
SEMVER_RE = re.compile(r"^v?(\d+(?:\.\d+)*)$")


def _parse_semver(tag: str) -> tuple[int, ...] | None:
    m = SEMVER_RE.fullmatch((tag or "").strip())
    if not m:
        return None
    return tuple(int(p) for p in m.group(1).split("."))


def _repo_slug(raw: str) -> str:
    s = (raw or "").strip().rstrip("/")
    if s.endswith(".git"):
        s = s[:-4]
    if s.startswith("https://github.com/"):
        s = s[len("https://github.com/") :]
    return s


def verify_bash_syntax(script_text: str) -> tuple[bool, str]:
    if not (script_text or "").strip():
        return False, "empty setup script"
    proc = subprocess.run(["bash", "-n"], input=script_text, capture_output=True, text=True)
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout or "bash -n failed").strip().splitlines()[0][:140]
    return True, ""


def _default_getter(url: str, *, headers: dict[str, str] | None = None) -> str:
    return gh_http.http_get_text(url, headers=headers, timeout=20, user_agent=USER_AGENT)


def check_nomount_stable(
    patch_config_path: Path,
    *,
    token: str = "",
    getter: Callable[..., str] = _default_getter,
) -> dict[str, Any]:
    cfg = json.loads(patch_config_path.read_text(encoding="utf-8"))
    nm = cfg.get("nomount") or {}
    repo = _repo_slug(str(nm.get("repo") or "maxsteeel/nomount"))
    current = str(((nm.get("channels") or {}).get("stable") or {}).get("ref") or "").strip()

    res: dict[str, Any] = {
        "repo": repo,
        "current": current,
        "latest": "",
        "published_at": "",
        "setup_valid": False,
        "has_update": False,
        "error": "",
    }
    try:
        rel_url = f"https://api.github.com/repos/{repo}/releases/latest"
        payload = json.loads(getter(rel_url, headers=gh_http.github_headers(token, user_agent=USER_AGENT)))
        latest = str(payload.get("tag_name") or "").strip()
        res["latest"] = latest
        res["published_at"] = str(payload.get("published_at") or "")[:10]
        if not latest:
            res["error"] = "latest release returned empty tag_name"
            return res

        cur_sv = _parse_semver(current)
        lat_sv = _parse_semver(latest)
        is_newer = (lat_sv > cur_sv) if (cur_sv and lat_sv) else (latest != current)
        if not is_newer:
            res["setup_valid"] = True
            return res

        setup_url = f"https://raw.githubusercontent.com/{repo}/{urllib.parse.quote(latest, safe='')}/kernel/setup.sh"
        setup_text = getter(setup_url, headers={"User-Agent": USER_AGENT})
        ok_sh, sh_err = verify_bash_syntax(setup_text)
        res["setup_valid"] = ok_sh
        if not ok_sh:
            res["error"] = f"setup.sh at {latest} failed bash -n: {sh_err}"
            return res
        res["has_update"] = True
    except Exception as exc:  # noqa: BLE001
        res["error"] = str(exc).splitlines()[0][:160]
    return res


def apply_nomount_update(patch_config_path: Path, new_tag: str) -> bool:
    if not new_tag.strip():
        return False
    raw_before = patch_config_path.read_text(encoding="utf-8")
    cfg = json.loads(raw_before)
    stable = cfg["nomount"]["channels"]["stable"]
    if str(stable.get("ref") or "").strip() == new_tag.strip():
        return False
    stable["ref"] = new_tag.strip()
    raw_after = json.dumps(cfg, indent=2) + "\n"
    if raw_after == raw_before:
        return False
    patch_config_path.write_text(raw_after, encoding="utf-8")
    return True


def check_managers_health(
    managers_path: Path,
    *,
    lkm_config_path: Path | None = None,
    token: str = "",
    getter: Callable[..., str] = _default_getter,
) -> list[dict[str, Any]]:
    managers = json.loads(managers_path.read_text(encoding="utf-8"))
    headers = gh_http.github_headers(token, user_agent=USER_AGENT)
    rows: list[dict[str, Any]] = []

    for key, entry in managers.items():
        if key == "none":
            continue
        repo = _repo_slug(str(entry.get("repo") or ""))
        ref = str(entry.get("ref") or "").strip()
        susfs_ref = str(entry.get("susfs_ref") or "").strip()
        setup = str(entry.get("setup") or "kernel/setup.sh").strip().lstrip("/")
        refs = [ref]
        if susfs_ref and susfs_ref != ref:
            refs.append(susfs_ref)
        for r in refs:
            row: dict[str, Any] = {
                "key": key if r == ref else f"{key} (susfs)",
                "repo": repo,
                "ref": r,
                "status": "OK",
                "sha": "",
                "detail": "branch and setup.sh verified",
            }
            try:
                enc = urllib.parse.quote(r, safe="")
                c_url = f"https://api.github.com/repos/{repo}/commits/{enc}"
                c_data = json.loads(getter(c_url, headers=headers))
                sha = str(c_data.get("sha") or "")[:12]
                if not sha:
                    raise RuntimeError("commit API returned empty sha")
                row["sha"] = sha

                raw_url = f"https://raw.githubusercontent.com/{repo}/{enc}/{setup}"
                script_text = getter(raw_url, headers={"User-Agent": USER_AGENT})
                ok_sh, sh_err = verify_bash_syntax(script_text)
                if not ok_sh:
                    row["status"] = "BROKEN"
                    row["detail"] = f"{setup} syntax error: {sh_err}"
            except Exception as exc:  # noqa: BLE001
                row["status"] = "BROKEN"
                row["detail"] = str(exc).splitlines()[0][:140]
            rows.append(row)

    if lkm_config_path is not None and lkm_config_path.is_file():
        lkm_cfg = json.loads(lkm_config_path.read_text(encoding="utf-8"))
        seen_pairs = {(r["repo"].lower(), r["ref"]) for r in rows}
        for vname, vobj in (lkm_cfg.get("variants") or {}).items():
            repo = _repo_slug(str(vobj.get("repo") or ""))
            branch = str(vobj.get("branch") or "").strip()
            if not repo or not branch or (repo.lower(), branch) in seen_pairs:
                continue
            seen_pairs.add((repo.lower(), branch))
            row = {
                "key": f"lkm:{vname}",
                "repo": repo,
                "ref": branch,
                "status": "OK",
                "sha": "",
                "detail": "LKM variant branch verified",
            }
            try:
                enc = urllib.parse.quote(branch, safe="")
                c_url = f"https://api.github.com/repos/{repo}/commits/{enc}"
                c_data = json.loads(getter(c_url, headers=headers))
                sha = str(c_data.get("sha") or "")[:12]
                if not sha:
                    raise RuntimeError("commit API returned empty sha")
                row["sha"] = sha
            except Exception as exc:  # noqa: BLE001
                row["status"] = "BROKEN"
                row["detail"] = str(exc).splitlines()[0][:140]
            rows.append(row)

    return rows


def render_summary(nomount_info: dict[str, Any], manager_rows: list[dict[str, Any]]) -> str:
    lines = ["### NoMount Stable & Root Manager Health", ""]
    nm_status = (
        f"Update available (`{nomount_info['current']}` -> `{nomount_info['latest']}`)"
        if nomount_info["has_update"]
        else (f"Error: {nomount_info['error']}" if nomount_info["error"] else f"Up to date (`{nomount_info['current']}`)")
    )
    lines.append(f"- **NoMount (`{nomount_info['repo']}`)**: {nm_status}")
    lines.extend(["", "| Manager | Repo & Ref | HEAD | Status | Detail |", "| --- | --- | --- | --- | --- |"])
    for r in manager_rows:
        detail = str(r["detail"]).replace("|", "\\|")
        lines.append(f"| `{r['key']}` | `{r['repo']}@{r['ref']}` | `{r['sha'] or 'n/a'}` | **{r['status']}** | {detail} |")
    lines.append("")
    return "\n".join(lines)


def render_nomount_pr_body(nomount_info: dict[str, Any], run_url: str = "") -> str:
    lines = [
        f"Automated bump of `config/patch.json` NoMount stable pin (`{nomount_info['current']}` -> `{nomount_info['latest']}`).",
        "",
        f"- Repository: `{nomount_info['repo']}`",
        f"- Published: `{nomount_info.get('published_at') or 'n/a'}`",
        "- Pre-flight check: `kernel/setup.sh` downloaded and verified with `bash -n`.",
        "",
    ]
    if run_url:
        lines.append(f"Triggered by workflow run: {run_url}")
        lines.append("")
    lines.append("Please wait for `Validate Builder` to pass before merging.")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--patch-config", type=Path, default=ROOT / "config" / "patch.json")
    parser.add_argument("--managers", type=Path, default=ROOT / "config" / "managers.json")
    parser.add_argument("--lkm-config", type=Path, default=ROOT / "config" / "aospa-lkm.json")
    parser.add_argument("--write-nomount-config", action="store_true")
    parser.add_argument("--pr-body-out", type=Path, default=None)
    parser.add_argument("--step-summary", type=Path, default=None)
    parser.add_argument("--github-output", type=Path, default=None)
    parser.add_argument("--send-telegram", action="store_true")
    parser.add_argument("--run-url", default="")
    args = parser.parse_args(argv)

    token = gh_http.env_github_token()
    nm_info = check_nomount_stable(args.patch_config, token=token)
    mgr_rows = check_managers_health(args.managers, lkm_config_path=args.lkm_config, token=token)

    nm_updated = False
    if args.write_nomount_config and nm_info["has_update"]:
        nm_updated = apply_nomount_update(args.patch_config, str(nm_info["latest"]))
        if args.pr_body_out is not None and nm_updated:
            args.pr_body_out.parent.mkdir(parents=True, exist_ok=True)
            args.pr_body_out.write_text(render_nomount_pr_body(nm_info, run_url=args.run_url), encoding="utf-8")

    md = render_summary(nm_info, mgr_rows)
    print(md)
    if args.step_summary is not None:
        args.step_summary.parent.mkdir(parents=True, exist_ok=True)
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(md)

    broken_mgrs = [r for r in mgr_rows if r["status"] != "OK"]
    if args.github_output is not None:
        args.github_output.parent.mkdir(parents=True, exist_ok=True)
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"nomount_has_update={'true' if nm_info['has_update'] else 'false'}\n")
            fh.write(f"nomount_config_updated={'true' if nm_updated else 'false'}\n")
            fh.write(f"nomount_latest={nm_info['latest']}\n")
            fh.write(f"broken_managers={len(broken_mgrs)}\n")

    if args.send_telegram and (nm_info["has_update"] or broken_mgrs):
        alert_lines: list[str] = []
        if nm_info["has_update"]:
            alert_lines.append(f"NoMount stable update: {nm_info['current']} -> {nm_info['latest']}")
        if broken_mgrs:
            alert_lines.append("Root manager health alert:")
            for r in broken_mgrs:
                alert_lines.append(f"- {r['key']} ({r['repo']}@{r['ref']}): {r['detail']}")
        if args.run_url:
            alert_lines.append(args.run_url)
        gh_http.send_telegram_text(
            os.environ.get("TELEGRAM_BOT_TOKEN", ""),
            os.environ.get("TELEGRAM_CHAT_ID", ""),
            "\n".join(alert_lines),
            default_topic=os.environ.get("TELEGRAM_TOPIC_ID", ""),
            label="Telegram NoMount/manager health notification",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
