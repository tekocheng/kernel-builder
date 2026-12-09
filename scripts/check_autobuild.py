#!/usr/bin/env python3
"""Check whether upstream kernel, manager, or SUSFS changed since the last auto-build release."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import plan as plan_mod  # noqa: E402

FINGERPRINT_RE = re.compile(r"<!--\s*autobuild-fingerprint:([0-9a-f]{16,64})\s*-->")


def _to_git_url(repo: str) -> str:
    text = (repo or "").strip()
    if not text:
        return ""
    if text.startswith(("https://", "http://", "git@", "ssh://", "file://", "/")):
        return text
    return f"https://github.com/{text}.git"


def ls_remote_sha(repo: str, ref: str) -> str:
    """Resolve a branch, tag, or commit SHA via git ls-remote without cloning."""
    ref = (ref or "").strip()
    if re.fullmatch(r"[0-9a-fA-F]{40}", ref):
        return ref.lower()
    url = _to_git_url(repo)
    if not url:
        return "none"
    query = ref or "HEAD"
    proc = subprocess.run(
        ["git", "ls-remote", url, query, f"refs/heads/{query}", f"refs/tags/{query}"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if proc.returncode != 0:
        return f"unresolved:{query}"
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        return f"unresolved:{query}"
    # Prefer exact refs/heads/<query> or refs/tags/<query>, otherwise first match.
    for want in (f"refs/heads/{query}", f"refs/tags/{query}", query):
        for line in lines:
            sha, _, refname = line.partition("\t")
            if refname == want and re.fullmatch(r"[0-9a-fA-F]{40}", sha):
                return sha.lower()
    return lines[0].split()[0].lower()


def compute_fingerprint(components: dict[str, str]) -> str:
    encoded = json.dumps(components, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def extract_fingerprint(body: str) -> str:
    match = FINGERPRINT_RE.search(body or "")
    return match.group(1) if match else ""


def fetch_last_release_fingerprint(repository: str, tag_prefix: str, token: str = "") -> tuple[str, str]:
    """Return (tag_name, fingerprint) from the newest release matching tag_prefix."""
    if not repository:
        return "", ""
    url = f"https://api.github.com/repos/{repository}/releases?per_page=30"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "kernel-builder-autobuild"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            releases = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, json.JSONDecodeError, OSError):
        return "", ""

    if not isinstance(releases, list):
        return "", ""
    for rel in releases:
        if not isinstance(rel, dict):
            continue
        tag = str(rel.get("tag_name") or "")
        if not tag.startswith(tag_prefix):
            continue
        fp = extract_fingerprint(str(rel.get("body") or ""))
        if fp:
            return tag, fp
    return "", ""


def resolve_manifest_kernel_target(source: dict) -> tuple[str, str]:
    """Resolve the underlying kernel project's (url, revision) from a manifest repo."""
    manifest_repo = str(source.get("manifest_repo", "")).strip()
    manifest_ref = str(source.get("manifest_ref", "")).strip()
    manifest_file = str(source.get("manifest_file") or "default.xml").strip()
    kernel_path = str(source.get("kernel_path", "")).strip()
    if not (manifest_repo and manifest_ref and kernel_path):
        return "", ""

    with tempfile.TemporaryDirectory(prefix="autobuild-manifest-") as tmp:
        mdir = Path(tmp) / "manifest"
        xml_path = mdir / manifest_file
        fetched_raw = False

        # Fast path: fetch raw XML directly for simple single-file GitHub manifests.
        if "/" in manifest_repo and not manifest_repo.startswith(("https://", "http://", "git@", "ssh://", "/")):
            raw_url = f"https://raw.githubusercontent.com/{manifest_repo}/{manifest_ref}/{manifest_file}"
            try:
                req = urllib.request.Request(raw_url, headers={"User-Agent": "kernel-builder-autobuild"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    xml_text = resp.read().decode("utf-8", errors="replace")
                if "<include" not in xml_text:
                    xml_path.parent.mkdir(parents=True, exist_ok=True)
                    xml_path.write_text(xml_text, encoding="utf-8")
                    fetched_raw = True
            except (urllib.error.URLError, OSError):
                fetched_raw = False

        if not fetched_raw:
            clone = subprocess.run(
                [
                    "git",
                    "clone",
                    "--depth=1",
                    "--single-branch",
                    "--branch",
                    manifest_ref,
                    _to_git_url(manifest_repo),
                    str(mdir),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
            if clone.returncode != 0 or not xml_path.is_file():
                return "", ""

        try:
            rows = plan_mod.manifest_project_rows(
                xml_path,
                list(source.get("manifest_skip") or []),
                kernel_path,
                "",
                manifest_root=mdir,
            )
        except SystemExit:
            return "", ""

        for url, rev, path in rows:
            if path == kernel_path:
                return url, rev
    return "", ""


def resolve_upstream_state(
    *,
    device_key: str,
    source_key: str,
    manager_key: str,
    susfs_choice: str,
    resolver=ls_remote_sha,
    manifest_resolver=resolve_manifest_kernel_target,
) -> dict[str, str]:
    device = plan_mod.load_device(device_key)
    if source_key not in plan_mod.SOURCES or source_key == "custom":
        raise SystemExit(f"Unsupported auto-build source '{source_key}'")
    source = plan_mod.SOURCES[source_key]
    susfs_patch = plan_mod.resolve_patch("susfs", susfs_choice, device, source)
    susfs_on = bool(susfs_patch["enabled"])
    mgr = plan_mod.resolve_manager(
        manager_key,
        susfs_on,
        "",
        str(susfs_patch.get("ksu_ref", "")),
    )

    manifest_sha = ""
    if source.get("fetch") == "manifest":
        manifest_sha = resolver(str(source.get("manifest_repo", "")), str(source.get("manifest_ref", "")))
        k_url, k_rev = manifest_resolver(source)
        if k_url and k_rev:
            kernel_sha = resolver(k_url, k_rev)
        else:
            kernel_sha = manifest_sha
    else:
        kernel_sha = resolver(str(source.get("repo", "")), str(source.get("ref", "")))

    if mgr["MANAGER"] == "none":
        manager_sha = "none"
    else:
        manager_sha = resolver(mgr["MANAGER_REPO"], mgr["MANAGER_REF"])

    if not susfs_on:
        susfs_sha = "none"
    else:
        susfs_ref = str(susfs_patch.get("ref") or susfs_patch.get("branch") or "")
        susfs_sha = resolver(str(susfs_patch["repo"]), susfs_ref)

    components = {
        "device": device_key,
        "source": source_key,
        "kernel_sha": kernel_sha,
        "manager": mgr["MANAGER"],
        "manager_sha": manager_sha,
        "susfs": str(susfs_choice).strip().lower(),
        "susfs_sha": susfs_sha,
    }
    if manifest_sha:
        components["manifest_sha"] = manifest_sha
    components["fingerprint"] = compute_fingerprint(components)
    return components


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="marble")
    parser.add_argument("--source", required=True)
    parser.add_argument("--manager", default="kernelsu")
    parser.add_argument("--susfs", default="stable")
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--github-output", type=Path, default=None)
    parser.add_argument("--step-summary", type=Path, default=None)
    args = parser.parse_args(argv)

    state = resolve_upstream_state(
        device_key=args.device,
        source_key=args.source,
        manager_key=args.manager,
        susfs_choice=args.susfs,
    )
    tag_prefix = f"autobuild-{args.device}-{args.source}-"
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    last_tag, last_fp = fetch_last_release_fingerprint(args.repository, tag_prefix, token)

    if args.force:
        needs_build = True
        reason = "forced via workflow_dispatch"
    elif not last_fp:
        needs_build = True
        reason = "no prior autobuild release found"
    elif last_fp != state["fingerprint"]:
        needs_build = True
        reason = f"upstream changed ({last_fp} -> {state['fingerprint']})"
    else:
        needs_build = False
        reason = f"up to date with {last_tag} ({last_fp})"

    print(f"[{args.source}] needs_build={needs_build} ({reason})")
    print(
        f"  kernel={state['kernel_sha'][:12]} manager={state['manager']}@{state['manager_sha'][:12]} "
        f"susfs={state['susfs']}@{state['susfs_sha'][:12]} fingerprint={state['fingerprint']}"
    )

    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"needs_build={'true' if needs_build else 'false'}\n")
            fh.write(f"fingerprint={state['fingerprint']}\n")
            fh.write(f"kernel_sha={state['kernel_sha'][:12]}\n")
            fh.write(f"manager_sha={state['manager_sha'][:12]}\n")
            fh.write(f"susfs_sha={state['susfs_sha'][:12]}\n")
            fh.write(f"last_tag={last_tag}\n")
            fh.write(f"reason={reason}\n")

    if args.step_summary:
        lines = [
            f"### Smart Auto-Build Check (`{args.device}` / `{args.source}`)",
            "",
            "| Field | Value |",
            "| --- | --- |",
            f"| **Decision** | **{'BUILD' if needs_build else 'SKIP'}** ({reason}) |",
            f"| **Kernel HEAD** | `{state['kernel_sha'][:12]}` |",
            f"| **Manager** | `{state['manager']}` (`{state['manager_sha'][:12]}`) |",
            f"| **SUSFS** | `{state['susfs']}` (`{state['susfs_sha'][:12]}`) |",
            f"| **Fingerprint** | `{state['fingerprint']}` |",
            "",
        ]
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
