#!/usr/bin/env python3
"""Prune older GitHub Releases while retaining the newest N releases per kernel source/variant.

Protected tags (such as ``melt-seed``) and draft releases (unless ``--include-drafts`` is passed)
are never deleted. Releases are grouped primarily by the embedded ``release-audit`` metadata marker
(``device/source``), falling back to release title/tag/asset heuristics for legacy releases.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import diff_release_audit  # noqa: E402
import gh_http  # noqa: E402

USER_AGENT = "kernel-builder-release-retention"
DEFAULT_PROTECTED_TAGS = frozenset({"melt-seed"})

_SOURCE_HEURISTICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("aospa-lkm", ("aospa-lkm", "kernelsu-lkm", "lkm-calcite", "lkm-beryl", "lkm-vauxite")),
    ("aospa-shadedark", ("aospa-shadedark", "aospa", "calcite")),
    ("evolutionx", ("evolutionx", "evolution-x", "evox")),
    ("pixelos", ("pixelos", "pixel-os")),
    ("lineage", ("lineage",)),
    ("crdroid", ("crdroid",)),
    ("infinityx", ("infinityx",)),
    ("lunaris", ("lunaris",)),
    ("bouquet", ("bouquet",)),
    ("melt", ("melt", "glow")),
    ("custom", ("custom",)),
)


def classify_release_group(release: dict[str, Any]) -> str:
    """Return a stable retention group key (e.g. ``marble/aospa-shadedark`` or ``marble/melt``)."""
    body = str(release.get("body") or "")
    parsed = diff_release_audit.parse_audit_marker(body)
    if parsed:
        src = str(parsed.get("source") or "").strip().lower()
        dev = str(parsed.get("device") or "marble").strip().lower() or "marble"
        if src:
            return f"{dev}/{src}"

    tag = str(release.get("tag_name") or "").strip().lower()
    name = str(release.get("name") or "").strip().lower()
    assets = " ".join(str((a or {}).get("name") or "").lower() for a in (release.get("assets") or []))
    haystack = f"{tag} {name} {assets}"
    for key, tokens in _SOURCE_HEURISTICS:
        if any(tok in haystack for tok in tokens):
            return f"marble/{key}"

    stripped = re.sub(r"[-_]?r\d+$", "", tag)
    return stripped or tag or "unknown"


def plan_release_pruning(
    releases: list[dict[str, Any]],
    *,
    keep_per_source: int,
    protected_tags: set[str] | frozenset[str] = DEFAULT_PROTECTED_TAGS,
    include_drafts: bool = False,
) -> dict[str, Any]:
    """Partition releases into kept, protected, and to_delete lists."""
    protected_lc = {t.strip().lower() for t in protected_tags if t.strip()}
    if keep_per_source <= 0:
        return {"groups": {}, "protected": [], "skipped_drafts": [], "to_delete": []}

    grouped: dict[str, list[dict[str, Any]]] = {}
    protected: list[dict[str, Any]] = []
    skipped_drafts: list[dict[str, Any]] = []

    for rel in releases:
        if not isinstance(rel, dict):
            continue
        tag = str(rel.get("tag_name") or "").strip()
        if tag.lower() in protected_lc:
            protected.append(rel)
            continue
        if rel.get("draft") and not include_drafts:
            skipped_drafts.append(rel)
            continue
        group = classify_release_group(rel)
        grouped.setdefault(group, []).append(rel)

    to_delete: list[dict[str, Any]] = []
    group_summary: dict[str, dict[str, Any]] = {}
    for group in sorted(grouped):
        items = grouped[group]
        items.sort(
            key=lambda r: (
                str(r.get("published_at") or r.get("created_at") or ""),
                int(r.get("id") or 0),
            ),
            reverse=True,
        )
        kept = items[:keep_per_source]
        prune = items[keep_per_source:]
        to_delete.extend(prune)
        group_summary[group] = {
            "total": len(items),
            "kept": [str(r.get("tag_name") or r.get("id")) for r in kept],
            "prune": [str(r.get("tag_name") or r.get("id")) for r in prune],
        }

    return {
        "groups": group_summary,
        "protected": [str(r.get("tag_name") or r.get("id")) for r in protected],
        "skipped_drafts": [str(r.get("tag_name") or r.get("id")) for r in skipped_drafts],
        "to_delete": to_delete,
    }


def _fetch_all_releases(
    repository: str,
    *,
    token: str = "",
    max_pages: int = 10,
    getter: Callable[..., bytes | str] | None = None,
) -> list[dict[str, Any]]:
    all_items: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        url = f"https://api.github.com/repos/{repository}/releases?per_page=100&page={page}"
        batch = gh_http.http_get_json(url, token=token, user_agent=USER_AGENT, getter=getter)
        if not isinstance(batch, list) or not batch:
            break
        all_items.extend(item for item in batch if isinstance(item, dict))
        if len(batch) < 100:
            break
    return all_items


def _api_delete(url: str, *, token: str, timeout: int = 20, retries: int = 3) -> int:
    attempts = max(1, retries)
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(
            url,
            headers=gh_http.github_headers(token, user_agent=USER_AGENT),
            method="DELETE",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return int(getattr(resp, "status", 204))
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 422):
                return exc.code
            if (exc.code == 429 or 500 <= exc.code < 600) and attempt < attempts:
                time.sleep(1.5 * attempt)
                continue
            raise
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError):
            if attempt < attempts:
                time.sleep(1.5 * attempt)
                continue
            raise
    return 0


def prune_releases(
    repository: str,
    *,
    keep_per_source: int,
    token: str = "",
    protected_tags: set[str] | frozenset[str] = DEFAULT_PROTECTED_TAGS,
    include_drafts: bool = False,
    delete_tags: bool = True,
    dry_run: bool = False,
    getter: Callable[..., bytes | str] | None = None,
    deleter: Callable[..., int] | None = None,
) -> dict[str, Any]:
    if not gh_http.GITHUB_REPO_RE.fullmatch(repository or ""):
        raise ValueError(f"Invalid repository: {repository!r}")

    del_fn = deleter or _api_delete
    releases = _fetch_all_releases(repository, token=token, getter=getter)
    plan = plan_release_pruning(
        releases,
        keep_per_source=keep_per_source,
        protected_tags=protected_tags,
        include_drafts=include_drafts,
    )

    deleted_releases: list[str] = []
    deleted_tags: list[str] = []
    errors: list[str] = []

    for rel in plan["to_delete"]:
        rel_id = rel.get("id")
        tag = str(rel.get("tag_name") or "").strip()
        label = tag or str(rel_id)
        if dry_run:
            deleted_releases.append(label)
            if delete_tags and tag and not rel.get("draft"):
                deleted_tags.append(tag)
            continue
        try:
            rel_status = del_fn(f"https://api.github.com/repos/{repository}/releases/{rel_id}", token=token)
            if 200 <= rel_status < 300:
                deleted_releases.append(label)
            else:
                errors.append(f"{label}: HTTP {rel_status}")
                continue
            if delete_tags and tag and not rel.get("draft"):
                quoted = urllib.parse.quote(tag, safe="/")
                status = del_fn(f"https://api.github.com/repos/{repository}/git/refs/tags/{quoted}", token=token)
                if 200 <= status < 300:
                    deleted_tags.append(tag)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label}: {exc}")

    return {
        "keep_per_source": keep_per_source,
        "dry_run": dry_run,
        "total_scanned": len(releases),
        "groups": plan["groups"],
        "protected": plan["protected"],
        "skipped_drafts": plan["skipped_drafts"],
        "deleted_releases": deleted_releases,
        "deleted_tags": deleted_tags,
        "errors": errors,
    }


def render_step_summary(report: dict[str, Any]) -> str:
    mode = " (dry-run)" if report.get("dry_run") else ""
    lines = [
        f"### Release Retention{mode}",
        "",
        f"Keeping newest **{report['keep_per_source']}** release(s) per source/variant "
        f"(scanned `{report['total_scanned']}`, pruned `{len(report['deleted_releases'])}`).",
        "",
    ]
    groups = report.get("groups") or {}
    if groups:
        lines.extend(["| Source Group | Total | Kept | Pruned |", "| --- | --- | --- | --- |"])
        for grp, info in groups.items():
            lines.append(
                f"| `{grp}` | {info['total']} | {len(info['kept'])} | {len(info['prune'])} |"
            )
        lines.append("")
    if report.get("protected"):
        lines.append(f"Protected tags untouched: {', '.join(f'`{t}`' for t in report['protected'])}")
        lines.append("")
    if report.get("errors"):
        lines.append("> [!WARNING]")
        for err in report["errors"]:
            lines.append(f"> - {err}")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, help="GitHub repository (owner/repo)")
    parser.add_argument("--keep-per-source", type=int, default=5, help="Newest releases to keep per source (0 disables)")
    parser.add_argument("--protect-tag", action="append", default=[], help="Additional tag to never delete (repeatable)")
    parser.add_argument("--include-drafts", action="store_true", help="Also prune draft releases")
    parser.add_argument("--keep-tags", action="store_true", help="Keep Git tags after deleting releases")
    parser.add_argument("--dry-run", action="store_true", help="Preview deletions without modifying GitHub")
    parser.add_argument("--step-summary", type=Path, default=None, help="Optional GITHUB_STEP_SUMMARY path")
    args = parser.parse_args(argv)

    if args.keep_per_source <= 0:
        print("Release retention disabled (keep_per_source <= 0).")
        return 0

    protected = set(DEFAULT_PROTECTED_TAGS) | {t.strip() for t in args.protect_tag if t.strip()}
    report = prune_releases(
        args.repository,
        keep_per_source=args.keep_per_source,
        token=gh_http.env_github_token(),
        protected_tags=protected,
        include_drafts=args.include_drafts,
        delete_tags=not args.keep_tags,
        dry_run=args.dry_run,
    )
    prefix = "[dry-run] " if args.dry_run else ""
    for tag in report["deleted_releases"]:
        print(f"{prefix}pruned release {tag}")
    print(
        f"{prefix}Scanned {report['total_scanned']} releases across {len(report['groups'])} source group(s); "
        f"pruned {len(report['deleted_releases'])} release(s)."
    )
    if args.step_summary is not None:
        args.step_summary.parent.mkdir(parents=True, exist_ok=True)
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(render_step_summary(report))
    if report["errors"]:
        for err in report["errors"]:
            print(f"::warning::Release prune error: {err}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
