#!/usr/bin/env python3
"""Check upstream simonpunk/susfs4ksu branches against pinned commits in config/patch.json.

Reports branch status and detected synced KernelSU commits to GitHub Step Summary
and optionally sends a Telegram alert (supporting multi-chat lists and forum topics)
when a new SUSFS release or upstream KernelSU sync commit is found.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATCH_CONFIG = ROOT / "config" / "patch.json"

try:
    from scripts.gh_http import http_get_text
except ImportError:  # pragma: no cover - direct script invocation
    sys.path.insert(0, str(ROOT))
    from scripts.gh_http import http_get_text
KSU_COMMIT_RE = re.compile(r"github\.com/tiann/KernelSU/commit/([0-9a-fA-F]{40})")
BUMP_VERSION_RE = re.compile(r"(?i)\bbump\s+version\s+to\s+v?([0-9][A-Za-z0-9._-]*)")


def gitlab_project_path(repo_url: str) -> str:
    parsed = urllib.parse.urlsplit(repo_url.strip())
    path = parsed.path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    if not path or "/" not in path:
        raise ValueError(f"Unsupported GitLab repository URL: {repo_url!r}")
    return path


def fetch_gitlab_commits(repo_url: str, branch: str, per_page: int = 30) -> list[dict]:
    project = urllib.parse.quote(gitlab_project_path(repo_url), safe="")
    ref = urllib.parse.quote(branch, safe="")
    url = f"https://gitlab.com/api/v4/projects/{project}/repository/commits?ref_name={ref}&per_page={per_page}"
    data = json.loads(http_get_text(url, user_agent="kernel-builder-susfs-checker/1.0"))
    if not isinstance(data, list):
        raise RuntimeError(f"Unexpected GitLab API payload for branch {branch}")
    return data


def extract_ksu_commit(message: str) -> str:
    match = KSU_COMMIT_RE.search(message or "")
    return match.group(1).lower() if match else ""


def extract_version_bump(title_or_msg: str) -> str:
    match = BUMP_VERSION_RE.search(title_or_msg or "")
    return f"v{match.group(1)}" if match else ""


def evaluate_branch(
    branch: str,
    pinned_ref: str,
    pinned_ksu_ref: str,
    commits: list[dict],
) -> dict[str, object]:
    if not commits:
        return {
            "branch": branch,
            "pinned_ref": pinned_ref,
            "pinned_ksu_ref": pinned_ksu_ref,
            "latest_tip_ref": "",
            "latest_tip_title": "",
            "latest_release_ref": "",
            "latest_release_version": "",
            "recommended_ksu_ref": "",
            "status": "error",
            "status_label": "No commits returned",
            "has_update": False,
        }

    latest_tip = commits[0]
    latest_tip_ref = str(latest_tip.get("id", "")).lower()
    latest_tip_title = str(latest_tip.get("title", "")).strip()

    latest_release: dict | None = None
    latest_release_version = ""
    for commit in commits:
        ver = extract_version_bump(str(commit.get("title", "")))
        if ver:
            latest_release = commit
            latest_release_version = ver
            break

    latest_release_ref = str(latest_release.get("id", "")).lower() if latest_release else ""
    release_ksu_ref = extract_ksu_commit(str(latest_release.get("message", ""))) if latest_release else ""

    latest_sync_ksu_ref = ""
    for commit in commits:
        found_ksu = extract_ksu_commit(str(commit.get("message", "")))
        if found_ksu:
            latest_sync_ksu_ref = found_ksu
            break

    recommended_ksu_ref = release_ksu_ref or latest_sync_ksu_ref
    pinned_ref_l = pinned_ref.lower()
    pinned_ksu_l = pinned_ksu_ref.lower()

    if latest_release_ref and latest_release_ref != pinned_ref_l:
        status = "new_release"
        status_label = f"New release ({latest_release_version})"
        has_update = True
    elif recommended_ksu_ref and pinned_ksu_l and recommended_ksu_ref != pinned_ksu_l:
        status = "ksu_sync"
        status_label = "Newer synced KernelSU commit"
        has_update = True
    elif latest_tip_ref and latest_tip_ref != pinned_ref_l:
        status = "tip_ahead"
        status_label = "Up to date (tip has non-release commits)"
        has_update = False
    else:
        status = "current"
        status_label = "Up to date"
        has_update = False

    return {
        "branch": branch,
        "pinned_ref": pinned_ref_l,
        "pinned_ksu_ref": pinned_ksu_l,
        "latest_tip_ref": latest_tip_ref,
        "latest_tip_title": latest_tip_title,
        "latest_release_ref": latest_release_ref,
        "latest_release_version": latest_release_version,
        "recommended_ksu_ref": recommended_ksu_ref,
        "status": status,
        "status_label": status_label,
        "has_update": has_update,
    }


def check_all_branches(
    patch_config_path: Path,
    fetcher: Callable[[str, str], list[dict]] = fetch_gitlab_commits,
) -> list[dict[str, object]]:
    config = json.loads(patch_config_path.read_text(encoding="utf-8"))
    susfs = config["susfs"]
    repo_url = susfs["repo"]
    stable = susfs["channels"]["stable"]
    refs = stable.get("refs") or {}
    ksu_refs = stable.get("ksu_refs") or {}
    default_ref = stable.get("ref", "")
    default_ksu = stable.get("ksu_ref", "")

    branches = list(refs.keys()) if refs else ["gki-android12-5.10"]
    results: list[dict[str, object]] = []
    for branch in branches:
        commits = fetcher(repo_url, branch)
        results.append(
            evaluate_branch(
                branch,
                refs.get(branch, default_ref),
                ksu_refs.get(branch, default_ksu),
                commits,
            )
        )
    return results


def render_step_summary(results: list[dict[str, object]]) -> str:
    any_update = any(bool(item["has_update"]) for item in results)
    heading = "### SUSFS Stable Update Check"
    banner = (
        "> **Updates detected** — review the recommended pins below and update `config/patch.json`."
        if any_update
        else "> All tracked SUSFS stable pins in `config/patch.json` are up to date."
    )
    lines = [
        heading,
        "",
        banner,
        "",
        "| Branch | Status | Pinned SUSFS | Latest Release / Tip | Pinned KernelSU | Detected Synced KernelSU |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in results:
        pinned = f"`{str(item['pinned_ref'])[:12] or 'n/a'}`"
        rel_ref = str(item["latest_release_ref"])
        rel_ver = str(item["latest_release_version"])
        tip_ref = str(item["latest_tip_ref"])
        if rel_ref:
            upstream_cell = f"`{rel_ref[:12]}` ({rel_ver})"
            if tip_ref and tip_ref != rel_ref:
                upstream_cell += f" · tip `{tip_ref[:12]}`"
        else:
            upstream_cell = f"tip `{tip_ref[:12] or 'n/a'}`"
        ksu_pinned = f"`{str(item['pinned_ksu_ref'])[:12] or 'n/a'}`"
        ksu_rec = f"`{str(item['recommended_ksu_ref'])[:12] or 'n/a'}`"
        lines.append(
            f"| `{item['branch']}` | {item['status_label']} | {pinned} | {upstream_cell} | {ksu_pinned} | {ksu_rec} |"
        )

    if any_update:
        suggested_refs = {
            str(item["branch"]): (str(item["latest_release_ref"]) or str(item["pinned_ref"]))
            for item in results
        }
        suggested_ksu_refs = {
            str(item["branch"]): (str(item["recommended_ksu_ref"]) or str(item["pinned_ksu_ref"]))
            for item in results
        }
        snippet = json.dumps({"refs": suggested_refs, "ksu_refs": suggested_ksu_refs}, indent=2)
        lines.extend(
            [
                "",
                "<details>",
                "<summary>Suggested <code>config/patch.json</code> stable pins</summary>",
                "",
                "```json",
                snippet,
                "```",
                "</details>",
            ]
        )

    lines.append("")
    return "\n".join(lines)


def render_telegram_message(results: list[dict[str, object]], run_url: str = "") -> str:
    any_update = any(bool(item["has_update"]) for item in results)
    header = "🔔 SUSFS Stable update detected" if any_update else "✅ SUSFS Stable pins are up to date"
    lines = [header]
    for item in results:
        branch = str(item["branch"])
        status_label = str(item["status_label"])
        pinned = str(item["pinned_ref"])[:12] or "n/a"
        target_ref = (str(item["latest_release_ref"]) or str(item["latest_tip_ref"]))[:12] or "n/a"
        ksu_ref = str(item["recommended_ksu_ref"])[:12]
        line = f"• {branch}: {status_label} (pinned {pinned} -> {target_ref})"
        if ksu_ref:
            line += f" | KSU {ksu_ref}"
        lines.append(line)
    if run_url:
        lines.append(run_url)
    return "\n".join(lines)


def parse_telegram_targets(raw_chat_ids: str, default_topic: str = "") -> list[tuple[str, str]]:
    default_topic_clean = default_topic.strip() if default_topic.strip().isdigit() else ""
    targets: list[tuple[str, str]] = []
    for token in re.split(r"[,\s]+", raw_chat_ids.strip()):
        if not token:
            continue
        match = re.fullmatch(r"([^:]+):([0-9]+)", token)
        if match:
            targets.append((match.group(1), match.group(2)))
        else:
            targets.append((token, default_topic_clean))
    return targets


def send_telegram_alert(
    bot_token: str,
    raw_chat_ids: str,
    text: str,
    *,
    default_topic: str = "",
) -> int:
    targets = parse_telegram_targets(raw_chat_ids, default_topic)
    if not bot_token.strip() or not targets:
        print("Telegram notification skipped: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not set")
        return 0
    sent = 0
    url = f"https://api.telegram.org/bot{bot_token.strip()}/sendMessage"
    for idx, (chat_id, topic_id) in enumerate(targets, start=1):
        payload: dict[str, str] = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": "true",
        }
        if topic_id:
            payload["message_thread_id"] = topic_id
        body = urllib.parse.urlencode(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                if 200 <= resp.status < 300:
                    sent += 1
                    print(f"Telegram alert sent to target {idx}")
        except (urllib.error.URLError, OSError) as exc:
            print(f"::warning::Telegram alert failed for target {idx}: {exc}", file=sys.stderr)
    return sent


def apply_updates_to_patch_config(
    patch_config_path: Path,
    results: list[dict[str, object]],
) -> bool:
    """Update config/patch.json stable pins from detected updates. Returns True if modified."""
    raw_before = patch_config_path.read_text(encoding="utf-8")
    config = json.loads(raw_before)
    stable = config["susfs"]["channels"]["stable"]
    refs = stable.setdefault("refs", {})
    ksu_refs = stable.setdefault("ksu_refs", {})

    changed = False
    for item in results:
        if not item.get("has_update"):
            continue
        branch = str(item["branch"])
        new_ref = str(item.get("latest_release_ref") or "").lower()
        new_ksu = str(item.get("recommended_ksu_ref") or "").lower()
        if new_ref and refs.get(branch, "").lower() != new_ref:
            refs[branch] = new_ref
            changed = True
        if new_ksu and ksu_refs.get(branch, "").lower() != new_ksu:
            ksu_refs[branch] = new_ksu
            changed = True

    default_branch = "gki-android12-5.10"
    if default_branch in refs and stable.get("ref", "").lower() != refs[default_branch].lower():
        stable["ref"] = refs[default_branch]
        changed = True
    if default_branch in ksu_refs and stable.get("ksu_ref", "").lower() != ksu_refs[default_branch].lower():
        stable["ksu_ref"] = ksu_refs[default_branch]
        changed = True

    if not changed:
        return False

    raw_after = json.dumps(config, indent=2) + "\n"
    if raw_after == raw_before:
        return False
    patch_config_path.write_text(raw_after, encoding="utf-8")
    return True


def render_pr_body(results: list[dict[str, object]], run_url: str = "") -> str:
    lines = [
        "Automated update of `config/patch.json` stable SUSFS and synced official KernelSU pins.",
        "",
        render_step_summary(results).strip(),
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
    parser.add_argument("--config", type=Path, default=DEFAULT_PATCH_CONFIG, help="Path to config/patch.json")
    parser.add_argument("--step-summary", type=Path, default=None, help="Append Markdown report to this file")
    parser.add_argument("--send-telegram", action="store_true", help="Send Telegram notification when updates are found")
    parser.add_argument("--notify-always", action="store_true", help="Send Telegram notification even when up to date")
    parser.add_argument("--write-config", action="store_true", help="Update --config in place when updates are found")
    parser.add_argument("--pr-body-out", type=Path, default=None, help="Write Markdown PR body to this file")
    parser.add_argument("--github-output", type=Path, default=None, help="Append has_update/config_updated outputs here")
    parser.add_argument("--run-url", default="", help="Optional workflow run URL to include in alerts and PR body")
    args = parser.parse_args(argv)

    results = check_all_branches(args.config)
    summary_md = render_step_summary(results)
    print(summary_md)

    if args.step_summary is not None:
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(summary_md)

    any_update = any(bool(item["has_update"]) for item in results)
    config_updated = False
    if args.write_config and any_update:
        config_updated = apply_updates_to_patch_config(args.config, results)
        if config_updated:
            print(f"Updated {args.config} with recommended SUSFS stable pins.")

    if args.pr_body_out is not None:
        args.pr_body_out.parent.mkdir(parents=True, exist_ok=True)
        args.pr_body_out.write_text(render_pr_body(results, run_url=args.run_url), encoding="utf-8")

    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"has_update={'true' if any_update else 'false'}\n")
            fh.write(f"config_updated={'true' if config_updated else 'false'}\n")

    if args.send_telegram and (any_update or args.notify_always):
        msg = render_telegram_message(results, run_url=args.run_url)
        send_telegram_alert(
            os.environ.get("TELEGRAM_BOT_TOKEN", ""),
            os.environ.get("TELEGRAM_CHAT_ID", ""),
            msg,
            default_topic=os.environ.get("TELEGRAM_TOPIC_ID", ""),
        )
    elif args.send_telegram:
        print("No SUSFS stable updates found; skipping Telegram notification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
