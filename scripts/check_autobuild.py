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
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import gh_http  # noqa: E402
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
    try:
        proc = subprocess.run(
            ["git", "ls-remote", url, query, f"refs/heads/{query}", f"refs/tags/{query}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired:
        return f"unresolved:{query}"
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


def fetch_releases(repository: str, token: str = "", *, per_page: int = 100) -> list[dict]:
    """Fetch recent GitHub releases once (including drafts when token has contents:write)."""
    if not repository:
        return []
    try:
        return gh_http.fetch_github_releases(
            repository,
            token=token,
            per_page=per_page,
            user_agent="kernel-builder-autobuild",
        )
    except (urllib.error.URLError, json.JSONDecodeError, OSError, ValueError):
        return []


def fetch_last_release_fingerprint(
    repository: str,
    tag_prefix: str,
    token: str = "",
    *,
    releases: list[dict] | None = None,
) -> tuple[str, str]:
    """Return (tag_name, fingerprint) from the newest release matching tag_prefix."""
    rel_list = releases if releases is not None else fetch_releases(repository, token, per_page=100)
    # GitHub returns draft releases ahead of all published releases regardless of age.
    # Sort matching candidates by creation/publish timestamp and id descending so stale
    # drafts never shadow newer published auto-build releases.
    matches: list[tuple[tuple[str, int], str, str]] = []
    for rel in rel_list:
        if not isinstance(rel, dict):
            continue
        tag = str(rel.get("tag_name") or "")
        if not tag.startswith(tag_prefix):
            continue
        fp = extract_fingerprint(str(rel.get("body") or ""))
        if not fp:
            continue
        ts = str(rel.get("published_at") or rel.get("created_at") or "")
        rid = int(rel.get("id") or 0)
        matches.append(((ts, rid), tag, fp))
    if not matches:
        return "", ""
    matches.sort(key=lambda item: item[0], reverse=True)
    _, tag, fp = matches[0]
    return tag, fp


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
                xml_text = gh_http.http_get_text(raw_url, user_agent="kernel-builder-autobuild")
                if "<include" not in xml_text:
                    xml_path.parent.mkdir(parents=True, exist_ok=True)
                    xml_path.write_text(xml_text, encoding="utf-8")
                    fetched_raw = True
            except (urllib.error.URLError, OSError):
                fetched_raw = False

        if not fetched_raw:
            try:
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
                    env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                )
            except subprocess.TimeoutExpired:
                return "", ""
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
    nomount_choice: str = "none",
    droidspaces: bool = False,
    extra_kconfig: str = "",
    uname_hash: bool = True,
    lto: str = "thin",
    build_boot_img: bool = False,
    post_boot_tweaks: bool = False,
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
            kernel_sha = "unresolved:manifest-kernel"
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

    norm_nomount = str(nomount_choice or "none").strip().lower() or "none"
    nomount_sha = "none"
    if norm_nomount not in {"none", "false"}:
        if source.get("builtin_nomount"):
            nomount_sha = "builtin"
        else:
            nm_patch = plan_mod.resolve_patch("nomount", norm_nomount, device, source)
            if nm_patch["enabled"]:
                nm_ref = str(nm_patch.get("ref") or nm_patch.get("branch") or "")
                nomount_sha = resolver(str(nm_patch["repo"]), nm_ref)

    norm_kconfig = " ".join(str(extra_kconfig or "").split())
    norm_lto = str(lto or "thin").strip().lower() or "thin"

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
    if norm_nomount not in {"none", "false"}:
        components["nomount"] = norm_nomount
        components["nomount_sha"] = nomount_sha
    if droidspaces:
        components["droidspaces"] = "true"
    if norm_kconfig:
        components["extra_kconfig"] = norm_kconfig
    if not uname_hash:
        components["uname_hash"] = "false"
    if norm_lto != "thin":
        components["lto"] = norm_lto
    if build_boot_img:
        components["build_boot_img"] = "true"
    if post_boot_tweaks:
        components["post_boot_tweaks"] = "true"
    components["fingerprint"] = compute_fingerprint(components)
    return components


def parse_source_list(raw: str) -> list[str]:
    """Parse a comma/space-separated source list, preserving order and dropping duplicates."""
    seen: set[str] = set()
    result: list[str] = []
    for token in re.split(r"[,\s]+", raw or ""):
        key = token.strip()
        if not key or key in seen:
            continue
        if key == "custom":
            raise SystemExit("Auto-build does not support source 'custom'")
        if key not in plan_mod.SOURCES:
            raise SystemExit(
                f"Unknown auto-build source '{key}'. Known: {', '.join(sorted(k for k in plan_mod.SOURCES if k != 'custom'))}"
            )
        seen.add(key)
        result.append(key)
    if not result:
        raise SystemExit("At least one auto-build kernel source must be specified")
    return result


def evaluate_autobuild_matrix(
    *,
    device_key: str,
    sources_list: list[str],
    manager_key: str,
    susfs_choice: str,
    nomount_choice: str = "none",
    droidspaces: bool = False,
    extra_kconfig: str = "",
    uname_hash: bool = True,
    lto: str = "thin",
    build_boot_img: bool = False,
    post_boot_tweaks: bool = False,
    publish_release: bool = False,
    repository: str = "",
    token: str = "",
    force: bool = False,
    state_resolver=None,
    fp_fetcher=None,
) -> tuple[list[dict[str, str]], list[dict[str, object]]]:
    """Evaluate all requested sources and return (matrix_entries_to_build, check_rows)."""
    resolve_fn = state_resolver or resolve_upstream_state
    cached_releases: list[dict] | None = None
    if fp_fetcher is None:
        cached_releases = fetch_releases(repository, token, per_page=100)
        fetch_fn = lambda r, p, t: fetch_last_release_fingerprint(r, p, t, releases=cached_releases)  # noqa: E731
    else:
        fetch_fn = fp_fetcher
    matrix_include: list[dict[str, str]] = []
    rows: list[dict[str, object]] = []
    norm_nomount = str(nomount_choice or "none").strip().lower() or "none"
    norm_kconfig = " ".join(str(extra_kconfig or "").split())
    norm_lto = str(lto or "thin").strip().lower() or "thin"

    for source_key in sources_list:
        resolve_kw: dict[str, object] = {
            "device_key": device_key,
            "source_key": source_key,
            "manager_key": manager_key,
            "susfs_choice": susfs_choice,
        }
        if (
            state_resolver is None
            or norm_nomount != "none"
            or droidspaces
            or norm_kconfig
            or not uname_hash
            or norm_lto != "thin"
            or build_boot_img
            or post_boot_tweaks
        ):
            resolve_kw.update(
                {
                    "nomount_choice": norm_nomount,
                    "droidspaces": droidspaces,
                    "extra_kconfig": norm_kconfig,
                    "uname_hash": uname_hash,
                    "lto": norm_lto,
                    "build_boot_img": build_boot_img,
                    "post_boot_tweaks": post_boot_tweaks,
                }
            )
        state = resolve_fn(**resolve_kw)
        tag_prefix = f"autobuild-{device_key}-{source_key}-r"
        last_tag, last_fp = fetch_fn(repository, tag_prefix, token)

        unresolved_fields = [
            f"{k}={state[k]}"
            for k in ("kernel_sha", "manifest_sha", "manager_sha", "susfs_sha", "nomount_sha")
            if str(state.get(k, "")).startswith("unresolved:")
        ]
        if force:
            needs_build = True
            reason = "forced via workflow_dispatch"
        elif unresolved_fields:
            needs_build = False
            reason = f"unresolved upstream ref ({', '.join(unresolved_fields)}); skipping to avoid spurious rebuild"
            print(f"::warning::[{source_key}] {reason}")
        elif not last_fp:
            needs_build = True
            reason = "no prior autobuild release found"
        elif last_fp != state["fingerprint"]:
            needs_build = True
            reason = f"upstream changed ({last_fp} -> {state['fingerprint']})"
        else:
            needs_build = False
            reason = f"up to date with {last_tag} ({last_fp})"

        src_cfg = plan_mod.SOURCES[source_key]
        tc_name, tc_entry = plan_mod.resolve_toolchain("auto", src_cfg)
        tc_id = plan_mod.toolchain_cache_id(tc_entry)

        rows.append(
            {
                "source": source_key,
                "needs_build": needs_build,
                "reason": reason,
                "state": state,
                "last_tag": last_tag,
                "toolchain": tc_name,
            }
        )
        if needs_build:
            matrix_include.append(
                {
                    "device": device_key,
                    "source": source_key,
                    "manager": manager_key,
                    "susfs": susfs_choice,
                    "nomount": norm_nomount,
                    "droidspaces": "true" if droidspaces else "false",
                    "extra_kconfig": norm_kconfig,
                    "uname_hash": "true" if uname_hash else "false",
                    "lto": norm_lto,
                    "build_boot_img": "true" if build_boot_img else "false",
                    "post_boot_tweaks": "true" if post_boot_tweaks else "false",
                    "publish_release": "true" if publish_release else "false",
                    "toolchain": tc_name,
                    "toolchain_id": tc_id,
                    "fingerprint": state["fingerprint"],
                    "kernel_sha": state["kernel_sha"][:12],
                }
            )

    return matrix_include, rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="marble")
    parser.add_argument("--source", default="")
    parser.add_argument("--sources", default="", help="Comma-separated kernel sources for multi-source auto-build")
    parser.add_argument("--manager", default="kernelsu")
    parser.add_argument("--susfs", default="stable")
    parser.add_argument("--nomount", default="none")
    parser.add_argument("--droidspaces", action="store_true")
    parser.add_argument("--extra-kconfig", default="")
    parser.add_argument("--no-uname-hash", action="store_true")
    parser.add_argument("--lto", default="thin")
    parser.add_argument("--build-boot-img", action="store_true")
    parser.add_argument("--post-boot-tweaks", action="store_true")
    parser.add_argument("--publish-release", action="store_true")
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--github-output", type=Path, default=None)
    parser.add_argument("--step-summary", type=Path, default=None)
    args = parser.parse_args(argv)

    raw_sources = args.sources.strip() or args.source.strip()
    sources_list = parse_source_list(raw_sources)
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    matrix_include, rows = evaluate_autobuild_matrix(
        device_key=args.device,
        sources_list=sources_list,
        manager_key=args.manager,
        susfs_choice=args.susfs,
        nomount_choice=args.nomount,
        droidspaces=args.droidspaces,
        extra_kconfig=args.extra_kconfig,
        uname_hash=not args.no_uname_hash,
        lto=args.lto,
        build_boot_img=args.build_boot_img,
        post_boot_tweaks=args.post_boot_tweaks,
        publish_release=args.publish_release,
        repository=args.repository,
        token=token,
        force=args.force,
    )

    for row in rows:
        state = row["state"]
        assert isinstance(state, dict)
        print(f"[{row['source']}] needs_build={row['needs_build']} ({row['reason']})")
        print(
            f"  kernel={state['kernel_sha'][:12]} manager={state['manager']}@{state['manager_sha'][:12]} "
            f"susfs={state['susfs']}@{state['susfs_sha'][:12]} fingerprint={state['fingerprint']}"
        )

    has_builds = bool(matrix_include)
    matrix_json = json.dumps({"include": matrix_include}, separators=(",", ":"))

    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"has_builds={'true' if has_builds else 'false'}\n")
            fh.write(f"build_matrix={matrix_json}\n")
            if len(rows) == 1:
                only = rows[0]
                st = only["state"]
                assert isinstance(st, dict)
                fh.write(f"needs_build={'true' if only['needs_build'] else 'false'}\n")
                fh.write(f"fingerprint={st['fingerprint']}\n")
                fh.write(f"kernel_sha={st['kernel_sha'][:12]}\n")
                fh.write(f"manager_sha={st['manager_sha'][:12]}\n")
                fh.write(f"susfs_sha={st['susfs_sha'][:12]}\n")
                fh.write(f"last_tag={only['last_tag']}\n")
                fh.write(f"reason={only['reason']}\n")

    if args.step_summary:
        lines = [
            f"### Smart Auto-Build Check (`{args.device}`)",
            "",
            "| Source | Decision | Kernel HEAD | Manager | SUSFS | Fingerprint | Reason |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for row in rows:
            st = row["state"]
            assert isinstance(st, dict)
            decision = "**BUILD**" if row["needs_build"] else "SKIP"
            lines.append(
                f"| `{row['source']}` | {decision} | `{st['kernel_sha'][:12]}` | "
                f"`{st['manager']}` (`{st['manager_sha'][:12]}`) | "
                f"`{st['susfs']}` (`{st['susfs_sha'][:12]}`) | "
                f"`{st['fingerprint']}` | {row['reason']} |"
            )
        lines.append("")
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
