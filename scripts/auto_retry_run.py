#!/usr/bin/env python3
"""Inspect a failed GitHub Actions build run and auto-retry once if the hosted runner crashed.

Detects infrastructure/OOM runner crashes (e.g. "The hosted runner lost communication with the server"
or a job that failed mid-step without reporting any failed step) via GitHub REST API check-run
annotations and job step states. Never retries normal compiler/patch failures or runs already on
attempt >= max_attempts.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shlex
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import dispatch_reproduce  # noqa: E402
import gh_http  # noqa: E402

USER_AGENT = "kernel-builder-auto-retry"
DEFAULT_MAX_ATTEMPTS = 2

RUNNER_CRASH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"lost communication with the server", re.IGNORECASE),
    re.compile(r"runner has received a shutdown signal", re.IGNORECASE),
    re.compile(r"runner.*(?:terminated|disconnected|died|vanished)", re.IGNORECASE),
    re.compile(r"failed to start the runner", re.IGNORECASE),
)

TRANSIENT_INFRA_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"the remote end hung up unexpectedly", re.IGNORECASE),
    re.compile(r"RPC failed;\s*HTTP\s+(?:500|502|503|504)\b", re.IGNORECASE),
    re.compile(r"\bHTTP\s+(?:500|502|503|504)\b", re.IGNORECASE),
    re.compile(r"\b(?:502 Bad Gateway|503 Service Unavailable|504 Gateway Timeout)\b", re.IGNORECASE),
    re.compile(r"(?:Failed to connect to|Could not resolve host).*(?:github|gitlab|googlesource)", re.IGNORECASE),
    re.compile(r"TLS handshake timeout", re.IGNORECASE),
    re.compile(r"curl:\s*\((?:28|35|52|56)\)", re.IGNORECASE),
    re.compile(r"unable to access 'https://(?:github|gitlab)\.com/.*':", re.IGNORECASE),
)

WATCHED_WORKFLOW_FILES = frozenset(
    {
        "build-aospa.yml",
        "build-aospa-lkm.yml",
        "build-aosp.yml",
        "build-custom.yml",
        "build-pzqqt.yml",
        "auto-build.yml",
    }
)


def _api_post(
    url: str,
    *,
    token: str,
    payload: dict[str, Any] | None = None,
    timeout: int = 20,
) -> tuple[int, str]:
    headers = gh_http.github_headers(token, user_agent=USER_AGENT)
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(getattr(resp, "status", 200)), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp is not None else ""
        raise RuntimeError(f"POST {url} returned HTTP {exc.code}: {body[:300]}") from exc


def is_runner_crash_annotation(message: str) -> bool:
    text = str(message or "")
    return any(pat.search(text) for pat in RUNNER_CRASH_PATTERNS)


def is_transient_infra_annotation(message: str) -> bool:
    text = str(message or "")
    return any(pat.search(text) for pat in TRANSIENT_INFRA_PATTERNS)


def detect_runner_crash(
    jobs: list[dict[str, Any]],
    annotations_by_job: dict[int, list[dict[str, Any]]],
    *,
    include_transient_network: bool = True,
) -> tuple[bool, list[str]]:
    """Return (is_retryable_infra_failure, reasons) from failed job records and annotations."""
    reasons: list[str] = []
    for job in jobs:
        if not isinstance(job, dict) or job.get("conclusion") != "failure":
            continue
        job_id = int(job.get("id") or 0)
        job_name = str(job.get("name") or f"job-{job_id}")

        matched_annotation = False
        for ann in annotations_by_job.get(job_id, []):
            msg = str((ann or {}).get("message") or "").strip()
            if is_runner_crash_annotation(msg) or (
                include_transient_network and is_transient_infra_annotation(msg)
            ):
                first_line = msg.splitlines()[0][:180]
                reasons.append(f"{job_name}: {first_line}")
                matched_annotation = True
                break
        if matched_annotation:
            continue

        steps = job.get("steps") if isinstance(job.get("steps"), list) else []
        if steps:
            failed_steps = [s for s in steps if isinstance(s, dict) and s.get("conclusion") == "failure"]
            interrupted_steps = [
                s
                for s in steps
                if isinstance(s, dict)
                and (s.get("status") == "in_progress" or s.get("conclusion") in (None, "cancelled"))
            ]
            if not failed_steps and interrupted_steps:
                step_name = str(interrupted_steps[-1].get("name") or "unknown step")
                reasons.append(f"{job_name}: job failed with no failed step (interrupted during '{step_name}')")

    return bool(reasons), reasons


def _workflow_basename(run: dict[str, Any]) -> str:
    raw = str(run.get("path") or "").strip()
    return Path(raw).name if raw else ""


def _parse_plan_env(raw_text: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for line in raw_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, raw_val = line.partition("=")
        key = key.strip()
        if not key:
            continue
        try:
            parts = shlex.split(raw_val, posix=True)
            parsed[key] = parts[0] if len(parts) == 1 else " ".join(parts)
        except ValueError:
            parsed[key] = raw_val.strip().strip("'\"")
    return parsed


def _plan_env_to_repro_item(plan: dict[str, str], wf_file: str) -> dict[str, Any] | None:
    """Reconstruct workflow dispatch inputs from release/plan.env when reproduce.json was not produced yet."""
    if not plan or str(plan.get("LTO") or "").strip().lower() != "full":
        return None
    inputs: dict[str, str] = {"device": plan.get("DEVICE") or "marble", "lto": "full"}
    src_key = str(plan.get("SOURCE_KEY") or "").strip()
    if wf_file == "build-custom.yml":
        fetch = str(plan.get("FETCH") or "manifest").strip()
        inputs["custom_type"] = fetch
        if fetch == "manifest":
            repo = str(plan.get("MANIFEST_REPO") or "").strip()
            ref = str(plan.get("MANIFEST_REF") or "").strip()
            inputs["custom_source"] = f"{repo}#{ref}" if repo and ref and "#" not in repo else repo
            if plan.get("KERNEL_PATH"):
                inputs["custom_path"] = str(plan["KERNEL_PATH"])
        else:
            repo = str(plan.get("KERNEL_REPO") or "").strip()
            ref = str(plan.get("KERNEL_REF") or "").strip()
            inputs["custom_source"] = f"{repo}#{ref}" if repo and ref and "#" not in repo else repo
    elif wf_file == "build-aosp.yml" and src_key:
        inputs["kernel_source"] = src_key

    if plan.get("SOURCE_REF_OVERRIDE"):
        inputs["source_ref"] = str(plan["SOURCE_REF_OVERRIDE"])

    mgr_tokens = [
        m.strip().lower()
        for m in re.split(r"[,\s]+", str(plan.get("MANAGER_LIST") or plan.get("MANAGER") or ""))
        if m.strip() and m.strip().lower() != "none"
    ]
    for mk, cb in dispatch_reproduce.MGR_CHECKBOX_MAP.items():
        inputs[cb] = "true" if mk in mgr_tokens else "false"

    susfs_req = str(plan.get("SUSFS_REQUESTED") or "").strip().lower() == "true"
    if susfs_req:
        inputs["susfs"] = "stable" if str(plan.get("SUSFS_REF") or "").strip() else "latest"
    else:
        inputs["susfs"] = "none"

    if str(plan.get("ENABLE_NOMOUNT") or "").strip().lower() == "true":
        nm_ref = str(plan.get("NOMOUNT_REF") or "").strip()
        inputs["nomount"] = "dev" if nm_ref in {"", "dev", "main"} else "stable"
    else:
        inputs["nomount"] = "none"

    inputs["droidspaces"] = "true" if str(plan.get("ENABLE_DROIDSPACES") or "").strip().lower() == "true" else "false"
    if plan.get("EXTRA_KCONFIG"):
        inputs["extra_kconfig"] = str(plan["EXTRA_KCONFIG"])
    if plan.get("TOOLCHAIN"):
        inputs["toolchain"] = str(plan["TOOLCHAIN"])
    if plan.get("BUILD_SCOPE"):
        inputs["build_scope"] = str(plan["BUILD_SCOPE"])
    if plan.get("KERNEL_NAME"):
        inputs["kernel_name"] = str(plan["KERNEL_NAME"])
    if str(plan.get("UNAME_HASH") or "").strip().lower() == "false":
        inputs["uname_hash"] = "false"
    if wf_file != "build-aospa.yml" and plan.get("UNAME_RUN_ID") and str(plan["UNAME_RUN_ID"]).lower() != "auto":
        inputs["uname_run_id"] = str(plan["UNAME_RUN_ID"])
    if str(plan.get("BUILD_BOOT_IMG") or "").strip().lower() == "true":
        inputs["build_boot_img"] = "true"
    return {"workflow": wf_file, "inputs": inputs}


def _load_plan_env_fallback_items(
    repository: str,
    run_id: str,
    wf_file: str,
    *,
    token: str = "",
    getter: Callable[..., bytes | str] | None = None,
) -> list[dict[str, Any]]:
    url = f"https://api.github.com/repos/{repository}/actions/runs/{run_id}/artifacts?per_page=30"
    payload = gh_http.http_get_json(url, token=token, user_agent=USER_AGENT, getter=getter)
    artifacts = payload.get("artifacts") if isinstance(payload, dict) else None
    if not isinstance(artifacts, list):
        return []
    fetch_bytes = getter or (lambda u, **kw: gh_http.http_get_bytes(u, user_agent=USER_AGENT, **kw))
    headers = gh_http.github_headers(token, user_agent=USER_AGENT)
    items: list[dict[str, Any]] = []
    for art in sorted(artifacts, key=lambda a: str(a.get("name") or "") if isinstance(a, dict) else ""):
        if not isinstance(art, dict) or art.get("expired"):
            continue
        dl_url = str(art.get("archive_download_url") or "")
        if not dl_url:
            continue
        blob = fetch_bytes(dl_url, headers=headers)
        if isinstance(blob, str):
            blob = blob.encode("utf-8")
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            for member in zf.infolist():
                if Path(member.filename).name != "plan.env" or member.file_size > 256 * 1024:
                    continue
                plan = _parse_plan_env(zf.read(member).decode("utf-8", errors="replace"))
                item = _plan_env_to_repro_item(plan, wf_file)
                if item is not None:
                    items.append(item)
    return items


def evaluate_and_retry(
    repository: str,
    run_id: str,
    *,
    token: str = "",
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    fallback_lto_thin: bool = True,
    dry_run: bool = False,
    getter: Callable[..., bytes | str] | None = None,
    poster: Callable[..., tuple[int, str]] | None = None,
) -> dict[str, Any]:
    """Inspect a workflow run and retry it once if it failed due to a runner crash."""
    if not gh_http.GITHUB_REPO_RE.fullmatch(repository or ""):
        raise ValueError(f"Invalid repository: {repository!r}")
    clean_id = str(run_id or "").strip()
    if not clean_id.isdigit():
        raise ValueError(f"Invalid run_id: {run_id!r}")

    post_fn = poster or _api_post
    run_url = f"https://api.github.com/repos/{repository}/actions/runs/{clean_id}"
    run = gh_http.http_get_json(run_url, token=token, user_agent=USER_AGENT, getter=getter)
    if not isinstance(run, dict):
        raise RuntimeError(f"Unexpected run payload for {clean_id}")

    wf_file = _workflow_basename(run)
    wf_name = str(run.get("name") or wf_file or "workflow")
    run_number = str(run.get("run_number") or "")
    conclusion = str(run.get("conclusion") or "")
    attempt = int(run.get("run_attempt") or 1)
    html_url = str(run.get("html_url") or f"https://github.com/{repository}/actions/runs/{clean_id}")
    head_branch = str(run.get("head_branch") or "main")

    base_report: dict[str, Any] = {
        "repository": repository,
        "run_id": clean_id,
        "run_number": run_number,
        "workflow": wf_name,
        "workflow_file": wf_file,
        "attempt": attempt,
        "conclusion": conclusion,
        "html_url": html_url,
        "action": "skip",
        "reason": "",
        "crash_reasons": [],
    }

    if wf_file and wf_file not in WATCHED_WORKFLOW_FILES:
        base_report["reason"] = f"workflow '{wf_file}' is not in watched build workflows"
        return base_report
    if conclusion != "failure":
        base_report["reason"] = f"run conclusion is '{conclusion or 'unknown'}' (only 'failure' is retried)"
        return base_report
    if attempt >= max_attempts:
        base_report["reason"] = f"already on attempt {attempt} (limit {max_attempts}); refusing to loop"
        return base_report

    jobs_url = f"https://api.github.com/repos/{repository}/actions/runs/{clean_id}/jobs?per_page=100"
    jobs_payload = gh_http.http_get_json(jobs_url, token=token, user_agent=USER_AGENT, getter=getter)
    jobs = jobs_payload.get("jobs", []) if isinstance(jobs_payload, dict) else []

    annotations_by_job: dict[int, list[dict[str, Any]]] = {}
    for job in jobs:
        if not isinstance(job, dict) or job.get("conclusion") != "failure":
            continue
        jid = int(job.get("id") or 0)
        if jid <= 0:
            continue
        ann_url = f"https://api.github.com/repos/{repository}/check-runs/{jid}/annotations"
        try:
            anns = gh_http.http_get_json(ann_url, token=token, user_agent=USER_AGENT, getter=getter)
            if isinstance(anns, list):
                annotations_by_job[jid] = anns
        except (urllib.error.URLError, ValueError, OSError):
            annotations_by_job[jid] = []

    is_crash, crash_reasons = detect_runner_crash(jobs, annotations_by_job)
    is_hard_runner_crash, _ = detect_runner_crash(jobs, annotations_by_job, include_transient_network=False)
    base_report["crash_reasons"] = crash_reasons
    if not is_crash:
        base_report["reason"] = "failure does not match a runner-loss / infrastructure crash"
        return base_report

    # Optional lto=full -> lto=thin fallback if reproduce.json was uploaded and no other build job succeeded.
    # Only downgrade LTO on an actual runner-loss/OOM crash, never on a transient git/HTTP 5xx outage.
    # On partial matrix runs (where one manager succeeded and another crashed), rerun-failed-jobs is safer
    # because it retries only the crashed job instead of re-dispatching the already-succeeded variant.
    succeeded_build_jobs = [
        j
        for j in jobs
        if isinstance(j, dict)
        and j.get("conclusion") == "success"
        and "plan" not in str(j.get("name") or "").lower()
    ]
    if (
        fallback_lto_thin
        and is_hard_runner_crash
        and not succeeded_build_jobs
        and wf_file in {"build-aospa.yml", "build-aosp.yml", "build-custom.yml"}
    ):
        try:
            load_kw: dict[str, Any] = {"token": token}
            if getter is not None:
                load_kw["getter"] = getter
            repro_items = dispatch_reproduce.load_from_run_id(repository, clean_id, **load_kw)
        except (Exception, SystemExit):  # noqa: BLE001
            repro_items = []
        if not repro_items:
            try:
                repro_items = _load_plan_env_fallback_items(
                    repository, clean_id, wf_file, token=token, getter=getter
                )
            except (Exception, SystemExit):  # noqa: BLE001
                repro_items = []
        full_lto_items: list[tuple[str, dict[str, str]]] = []
        for it in repro_items:
            raw_in = dict(it.get("inputs") or {})
            target_wf, norm_in, _ = dispatch_reproduce.resolve_workflow_target(str(it.get("workflow") or ""), raw_in)
            if target_wf == wf_file and str(norm_in.get("lto") or "").lower() == "full":
                full_lto_items.append((target_wf, norm_in))
        if len(full_lto_items) == 1:
            target_wf, inputs = full_lto_items[0]
            inputs = dict(inputs)
            inputs["lto"] = "thin"
            filtered, _ = dispatch_reproduce.filter_and_apply_overrides(target_wf, inputs)
            dispatch_url = f"https://api.github.com/repos/{repository}/actions/workflows/{target_wf}/dispatches"
            if dry_run:
                base_report["action"] = "dry-run-dispatch-thin"
                base_report["reason"] = "would re-dispatch with lto=thin fallback"
                base_report["dispatch_inputs"] = filtered
                return base_report
            post_fn(dispatch_url, token=token, payload={"ref": head_branch, "inputs": filtered})
            base_report["action"] = "dispatched-thin"
            base_report["reason"] = "re-dispatched workflow with lto=thin fallback after runner crash"
            base_report["dispatch_inputs"] = filtered
            return base_report

    rerun_url = f"https://api.github.com/repos/{repository}/actions/runs/{clean_id}/rerun-failed-jobs"
    if dry_run:
        base_report["action"] = "dry-run-rerun"
        base_report["reason"] = f"would call rerun-failed-jobs (attempt {attempt + 1})"
        return base_report
    post_fn(rerun_url, token=token)
    base_report["action"] = "rerun-failed-jobs"
    base_report["reason"] = f"triggered rerun-failed-jobs (attempt {attempt + 1})"
    return base_report


def _md_cell(value: str) -> str:
    return str(value or "").replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def render_step_summary(report: dict[str, Any]) -> str:
    lines = [
        "### Auto-Retry Watcher",
        "",
        "| Field | Value |",
        "| --- | --- |",
        f"| **Target Run** | `{_md_cell(report['workflow'])}` ([#{report['run_number'] or report['run_id']}]({report['html_url']})) |",
        f"| **Attempt / Conclusion** | `{report['attempt']}` / `{report['conclusion'] or 'unknown'}` |",
        f"| **Action** | `{report['action']}` |",
        f"| **Reason** | {_md_cell(report['reason'])} |",
    ]
    if report.get("crash_reasons"):
        lines.append(f"| **Detected Signals** | {_md_cell('; '.join(report['crash_reasons']))} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, help="GitHub repository (owner/repo)")
    parser.add_argument("--run-id", required=True, help="Failed workflow run ID")
    parser.add_argument("--max-attempts", type=int, default=DEFAULT_MAX_ATTEMPTS, help="Max total attempts (default: 2)")
    parser.add_argument("--fallback-lto-thin", action="store_true", help="Fallback lto=full to thin when reproduce.json is available")
    parser.add_argument("--dry-run", action="store_true", help="Preview decision without calling retry endpoints")
    parser.add_argument("--step-summary", type=Path, default=None, help="Optional GITHUB_STEP_SUMMARY path")
    parser.add_argument("--send-telegram", action="store_true", help="Notify Telegram when a retry is dispatched")
    args = parser.parse_args(argv)

    token = gh_http.env_github_token()
    report = evaluate_and_retry(
        args.repository,
        args.run_id,
        token=token,
        max_attempts=max(1, args.max_attempts),
        fallback_lto_thin=args.fallback_lto_thin,
        dry_run=args.dry_run,
    )
    print(f"Auto-retry [{report['action']}]: {report['reason']}")
    if args.step_summary is not None:
        args.step_summary.parent.mkdir(parents=True, exist_ok=True)
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(render_step_summary(report))

    if args.send_telegram and report["action"] in {"rerun-failed-jobs", "dispatched-thin"}:
        msg = (
            f"Auto-retry triggered\n"
            f"Workflow: {report['workflow']} (#{report['run_number'] or report['run_id']})\n"
            f"Action: {report['reason']}\n"
            f"Run: {report['html_url']}"
        )
        gh_http.send_telegram_text(
            os.environ.get("TELEGRAM_BOT_TOKEN", ""),
            os.environ.get("TELEGRAM_CHAT_ID", ""),
            msg,
            default_topic=os.environ.get("TELEGRAM_TOPIC_ID", ""),
            label="Telegram auto-retry notification",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
