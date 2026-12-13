#!/usr/bin/env python3
"""Compare built kernel audit snapshots against the previous GitHub Release."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent

try:
    from scripts import check_kmi_symvers
    from scripts.gh_http import GITHUB_REPO_RE, github_headers, http_get_text
except ImportError:  # pragma: no cover - direct script invocation
    sys.path.insert(0, str(ROOT))
    from scripts import check_kmi_symvers
    from scripts.gh_http import GITHUB_REPO_RE, github_headers, http_get_text

AUDIT_MARKER_RE = re.compile(r"<!--\s*release-audit:\s*(\{.*?\})\s*-->")
REPRO_MARKER_RE = re.compile(r"<!--\s*release-reproduce:(\{.*?\})\s*-->")
KERNEL_SOURCE_ROW_RE = re.compile(
    r"\|\s*\*?\*?Kernel Source\*?\*?\s*\|\s*`([^`@|]+)@[^`|]*`\s*\(`([0-9a-fA-F]{7,40})`\)"
)
MAX_CHANGELOG_COMMITS = 30

# Alert if kernel Image or flashable ZIP size jumps or shrinks by >= 2 MiB between consecutive releases.
IMAGE_DELTA_WARN_BYTES = 2 * 1024 * 1024
ZIP_DELTA_WARN_BYTES = 2 * 1024 * 1024

# Critical kernel features that should emit a regression alert when silently dropped
# between consecutive releases of the same target.
CRITICAL_TRACKED_KEYS: tuple[str, ...] = (
    "KSU",
    "KSU_SUSFS",
    "NOMOUNT",
    "NTSYNC",
    "LRU_GEN",
    "LRU_GEN_ENABLED",
    "SHADOW_CALL_STACK",
    "TCP_CONG_BBR",
    "WIREGUARD",
    "ZRAM",
)
MANAGER_SCOPED_KEYS: frozenset[str] = frozenset({"KSU", "KSU_SUSFS", "NOMOUNT"})


def _http_get_text(url: str, *, headers: dict[str, str] | None = None, timeout: int = 20) -> str:
    return http_get_text(
        url,
        headers=headers,
        timeout=timeout,
        user_agent="kernel-builder-release-diff",
    )


def normalize_github_repo(raw: str) -> str:
    """Extract 'owner/repo' from a GitHub URL or slug, or return '' if non-GitHub."""
    text = str(raw or "").strip()
    if not text:
        return ""
    m = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([^/\s]+/[^/\s#?]+?)(?:\.git)?/?$", text, re.IGNORECASE)
    if m:
        slug = m.group(1)
        return slug if GITHUB_REPO_RE.fullmatch(slug) else ""
    clean = text[:-4] if text.endswith(".git") else text
    return clean if GITHUB_REPO_RE.fullmatch(clean) else ""


def _resolve_manifest_kernel_repo(source: dict[str, Any]) -> str:
    direct = normalize_github_repo(str(source.get("repository") or ""))
    if direct:
        return direct
    kpath = str(source.get("kernel_path") or "").strip()
    for proj in source.get("manifest_projects") or []:
        if not isinstance(proj, dict):
            continue
        if kpath and str(proj.get("path") or "").strip() == kpath:
            slug = normalize_github_repo(str(proj.get("url") or ""))
            if slug:
                return slug
    return ""


def extract_kernel_source_from_body(body: str) -> tuple[str, str]:
    """Fallback parser for legacy release bodies without kernel_commit in release-audit."""
    m = KERNEL_SOURCE_ROW_RE.search(body or "")
    if not m:
        return "", ""
    return normalize_github_repo(m.group(1)), m.group(2).strip()


def collect_audit_snapshot(artifacts_dir: Path) -> dict[str, Any]:
    """Collect a compact, marker-safe audit snapshot from downloaded workflow artifacts."""
    entries: list[dict[str, Any]] = []
    device = ""
    source = ""
    kernel_repo = ""
    kernel_commit = ""

    for path in sorted(artifacts_dir.rglob("build-manifest.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        src_obj = data.get("source") or {}
        dev = str((data.get("device") or {}).get("key") or "")
        src = str(src_obj.get("key") or "")
        mgr = str((data.get("manager") or {}).get("key") or "")
        if not device and dev:
            device = dev
        if not source and src:
            source = src
        if not kernel_repo:
            kernel_repo = _resolve_manifest_kernel_repo(src_obj)
        raw_commit = str(src_obj.get("commit") or "").strip()
        if not kernel_commit and re.fullmatch(r"[0-9a-fA-F]{7,40}", raw_commit):
            kernel_commit = raw_commit
        build = data.get("build") or {}
        audit = build.get("audit") if isinstance(build.get("audit"), dict) else {}
        stats = build.get("stats") if isinstance(build.get("stats"), dict) else {}
        cfg = audit.get("config") if isinstance(audit.get("config"), dict) else {}
        zip_entry = next(
            (
                a
                for a in (data.get("artifacts") or [])
                if str(a.get("name", "")).endswith(".zip")
                and not str(a.get("name", "")).lower().startswith("restore-boot-")
            ),
            None,
        ) or next(
            (a for a in (data.get("artifacts") or []) if str(a.get("name", "")).endswith(".zip")),
            None,
        )
        zip_name = str((zip_entry or {}).get("name") or "")
        zip_size_bytes = int((zip_entry or {}).get("size_bytes") or (zip_entry or {}).get("size") or 0)
        if zip_size_bytes <= 0 and zip_name:
            cand_zip = path.parent / zip_name
            if cand_zip.is_file():
                zip_size_bytes = cand_zip.stat().st_size
        kmi_raw = build.get("kmi") if isinstance(build.get("kmi"), dict) else None
        if kmi_raw is None:
            kmi_file = path.parent / "kmi-check.json"
            if kmi_file.is_file():
                try:
                    kmi_raw = json.loads(kmi_file.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    kmi_raw = None
        kmi_compact = check_kmi_symvers.compact_kmi_summary(kmi_raw)
        entry: dict[str, Any] = {
            "key": f"{src}/{mgr}" if mgr else src or path.parent.name,
            "zip_name": zip_name,
            "image_size_bytes": int(audit.get("image_size_bytes") or 0),
            "modules_count": int(audit.get("modules_count") or 0),
            "dtbs_count": int(audit.get("dtbs_count") or 0),
            "lto": str(cfg.get("lto") or ""),
            "cfi": str(cfg.get("cfi") or ""),
            "ksu": str(cfg.get("ksu") or ""),
            "susfs": str(cfg.get("susfs") or ""),
            "nomount": str(cfg.get("nomount") or ""),
            "tcp_cong": str(cfg.get("tcp_cong") or ""),
            "tracked": dict(cfg.get("tracked") or {}),
        }
        if zip_size_bytes > 0:
            entry["zip_size_bytes"] = zip_size_bytes
        if kmi_compact is not None:
            entry["kmi"] = kmi_compact
        if isinstance(stats.get("duration_seconds"), int):
            entry["duration_seconds"] = stats["duration_seconds"]
        if isinstance(stats.get("ccache_hit_rate_pct"), (int, float)):
            entry["ccache_hit_rate_pct"] = round(float(stats["ccache_hit_rate_pct"]), 1)
        entries.append(entry)

    for path in sorted(artifacts_dir.rglob("pzqqt-manifest.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        variant = str(data.get("variant_label") or "pzqqt").lower()
        if not device:
            device = "marble"
        if not source:
            source = variant
        if not kernel_repo:
            kernel_repo = normalize_github_repo(str(data.get("kernel_repository") or ""))
        raw_commit = str(data.get("kernel_commit") or data.get("short_sha") or "").strip()
        if not kernel_commit and re.fullmatch(r"[0-9a-fA-F]{7,40}", raw_commit):
            kernel_commit = raw_commit
        audit = data.get("kernel_audit") if isinstance(data.get("kernel_audit"), dict) else {}
        stats = data.get("build_stats") if isinstance(data.get("build_stats"), dict) else {}
        cfg = audit.get("config") if isinstance(audit.get("config"), dict) else {}
        zip_name = str(data.get("zip_name") or "")
        zip_size_bytes = int(data.get("zip_size_bytes") or 0)
        if zip_size_bytes <= 0 and zip_name:
            cand_zip = path.parent / zip_name
            if cand_zip.is_file():
                zip_size_bytes = cand_zip.stat().st_size
        kmi_raw = data.get("kmi") if isinstance(data.get("kmi"), dict) else None
        if kmi_raw is None:
            kmi_file = path.parent / "kmi-check.json"
            if kmi_file.is_file():
                try:
                    kmi_raw = json.loads(kmi_file.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    kmi_raw = None
        kmi_compact = check_kmi_symvers.compact_kmi_summary(kmi_raw)
        entry = {
            "key": variant,
            "zip_name": zip_name,
            "image_size_bytes": int(audit.get("image_size_bytes") or 0),
            "modules_count": int(audit.get("modules_count") or 0),
            "dtbs_count": int(audit.get("dtbs_count") or 0),
            "lto": str(cfg.get("lto") or ""),
            "cfi": str(cfg.get("cfi") or ""),
            "ksu": str(cfg.get("ksu") or ""),
            "susfs": str(cfg.get("susfs") or ""),
            "nomount": str(cfg.get("nomount") or ""),
            "tcp_cong": str(cfg.get("tcp_cong") or ""),
            "tracked": dict(cfg.get("tracked") or {}),
        }
        if zip_size_bytes > 0:
            entry["zip_size_bytes"] = zip_size_bytes
        if kmi_compact is not None:
            entry["kmi"] = kmi_compact
        if isinstance(stats.get("duration_seconds"), int):
            entry["duration_seconds"] = stats["duration_seconds"]
        if isinstance(stats.get("ccache_hit_rate_pct"), (int, float)):
            entry["ccache_hit_rate_pct"] = round(float(stats["ccache_hit_rate_pct"]), 1)
        entries.append(entry)

    snap: dict[str, Any] = {
        "v": 1,
        "device": device,
        "source": source,
        "entries": entries,
    }
    if kernel_repo:
        snap["kernel_repo"] = kernel_repo
    if kernel_commit:
        snap["kernel_commit"] = kernel_commit
    return snap


def collect_reproduce_snapshot(artifacts_dir: Path) -> dict[str, Any]:
    """Collect compact reproduce specs from downloaded workflow artifacts."""
    items: list[dict[str, Any]] = []
    for path in sorted(artifacts_dir.rglob("reproduce.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("workflow") and isinstance(data.get("inputs"), dict):
            items.append(
                {
                    "workflow": str(data["workflow"]),
                    "inputs": {str(k): str(v) for k, v in data["inputs"].items() if str(v) != ""},
                }
            )
    return {"v": 1, "items": items}


def encode_marker(prefix: str, payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    # Prevent accidental HTML comment termination inside values.
    safe = raw.replace("--", "\\u002d\\u002d")
    return f"<!-- {prefix}:{safe} -->"


def parse_audit_marker(body: str) -> dict[str, Any] | None:
    match = AUDIT_MARKER_RE.search(body or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) and isinstance(data.get("entries"), list) else None


def parse_reproduce_marker(body: str) -> dict[str, Any] | None:
    match = REPRO_MARKER_RE.search(body or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) and isinstance(data.get("items"), list) else None


def find_previous_release_audit(
    repository: str,
    *,
    device: str,
    source: str,
    current_tag: str = "",
    token: str = "",
    max_pages: int = 5,
    getter: Callable[..., str] = _http_get_text,
) -> tuple[str, dict[str, Any]] | None:
    if not repository or "/" not in repository or not source:
        return None
    headers = github_headers(token, user_agent="kernel-builder-release-diff")
    for page in range(1, max(1, max_pages) + 1):
        suffix = f"&page={page}" if page > 1 else ""
        url = f"https://api.github.com/repos/{repository}/releases?per_page=100{suffix}"
        try:
            releases = json.loads(getter(url, headers=headers))
        except (urllib.error.URLError, http.client.HTTPException, json.JSONDecodeError, OSError):
            return None
        if not isinstance(releases, list) or not releases:
            return None
        for rel in releases:
            if not isinstance(rel, dict) or rel.get("draft"):
                continue
            tag = str(rel.get("tag_name") or "")
            if current_tag and tag == current_tag:
                continue
            body = str(rel.get("body") or "")
            parsed = parse_audit_marker(body)
            if not parsed:
                continue
            if str(parsed.get("source") or "") != source:
                continue
            if device and str(parsed.get("device") or "") not in ("", device):
                continue
            if not parsed.get("kernel_commit"):
                fb_repo, fb_commit = extract_kernel_source_from_body(body)
                if fb_commit:
                    parsed = dict(parsed)
                    parsed["kernel_commit"] = fb_commit
                    if fb_repo and not parsed.get("kernel_repo"):
                        parsed["kernel_repo"] = fb_repo
            return tag, parsed
        if len(releases) < 100:
            break
    return None


def fetch_inter_release_changelog(
    kernel_repo: str,
    prev_commit: str,
    cur_commit: str,
    *,
    token: str = "",
    max_commits: int = MAX_CHANGELOG_COMMITS,
    getter: Callable[..., str] = _http_get_text,
) -> dict[str, Any] | None:
    """Fetch upstream kernel commits between prev_commit and cur_commit via GitHub Compare API."""
    repo = normalize_github_repo(kernel_repo)
    prev = str(prev_commit or "").strip()
    cur = str(cur_commit or "").strip()
    if not repo or not prev or not cur:
        return None
    if prev.lower() == cur.lower() or cur.lower().startswith(prev.lower()) or prev.lower().startswith(cur.lower()):
        return {"status": "identical", "repo": repo, "prev": prev[:12], "cur": cur[:12], "commits": [], "total_commits": 0, "compare_url": ""}

    headers = github_headers(token, user_agent="kernel-builder-release-diff")
    spec = f"{urllib.parse.quote(prev, safe='')}...{urllib.parse.quote(cur, safe='')}"
    url = f"https://api.github.com/repos/{repo}/compare/{spec}"
    try:
        payload = json.loads(getter(url, headers=headers))
    except (urllib.error.URLError, http.client.HTTPException, json.JSONDecodeError, OSError):
        return None
    if not isinstance(payload, dict):
        return None

    raw_commits = payload.get("commits") if isinstance(payload.get("commits"), list) else []
    non_merge = [c for c in raw_commits if isinstance(c, dict) and len(c.get("parents") or []) <= 1]
    selected = non_merge if non_merge else [c for c in raw_commits if isinstance(c, dict)]
    # Show newest commits first.
    selected = list(reversed(selected))

    entries: list[dict[str, str]] = []
    for item in selected[:max_commits]:
        sha = str(item.get("sha") or "")
        msg = str(((item.get("commit") or {}).get("message") or "")).splitlines()
        subject = msg[0].strip() if msg else ""
        if sha and subject:
            entries.append(
                {
                    "sha": sha[:10],
                    "subject": subject,
                    "url": str(item.get("html_url") or f"https://github.com/{repo}/commit/{sha}"),
                }
            )
    total = int(payload.get("total_commits") or len(raw_commits))
    # Count commits omitted by either GitHub's 250-commit compare cap or max_commits truncation
    # (excluding merge commits intentionally filtered out).
    omitted = max(0, total - len(raw_commits)) + max(0, len(selected) - len(entries))
    display_count = len(selected) if total <= len(raw_commits) else total
    return {
        "status": str(payload.get("status") or "ahead"),
        "repo": repo,
        "prev": prev[:12],
        "cur": cur[:12],
        "total_commits": display_count,
        "omitted_commits": omitted,
        "commits": entries,
        "compare_url": str(payload.get("html_url") or f"https://github.com/{repo}/compare/{prev[:12]}...{cur[:12]}"),
    }


def _escape_md_inline_html(text: str) -> str:
    return str(text or "").replace("<", "&lt;").replace(">", "&gt;")


def render_changelog_markdown(changelog: dict[str, Any] | None, previous_tag: str) -> str:
    if not changelog:
        return ""
    if changelog.get("status") == "identical":
        return f"No new upstream kernel commits since `{previous_tag}` (`{changelog['cur']}`).\n"
    commits = changelog.get("commits") or []
    total = int(changelog.get("total_commits") or len(commits))
    omitted = int(changelog.get("omitted_commits") or 0)
    if not commits:
        return ""
    compare_url = str(changelog.get("compare_url") or "")
    lines = [
        "<details>",
        f"<summary>Changes since {previous_tag} ({total} kernel commit(s))</summary>",
        "",
    ]
    for item in commits:
        lines.append(f"- [`{item['sha']}`]({item['url']}) {_escape_md_inline_html(item['subject'])}")
    if omitted > 0:
        lines.append(f"- *(+{omitted} more commit(s))*")
    if compare_url:
        lines.extend(["", f"Full compare: `{changelog['prev']}...{changelog['cur']}` ([GitHub diff]({compare_url}))"])
    lines.extend(["", "</details>", ""])
    return "\n".join(lines)


def _fmt_mib(size_bytes: int) -> str:
    return f"{size_bytes / (1024 * 1024):.2f} MiB"


def _fmt_signed_mib(delta_bytes: int) -> str:
    sign = "+" if delta_bytes >= 0 else "-"
    return f"{sign}{abs(delta_bytes) / (1024 * 1024):.2f} MiB"


def _fmt_signed_int(delta: int) -> str:
    return f"+{delta}" if delta >= 0 else str(delta)


def diff_snapshots(
    current: dict[str, Any],
    previous: dict[str, Any],
    previous_tag: str,
) -> dict[str, Any]:
    prev_entries = previous.get("entries") or []
    prev_by_key = {str(item.get("key") or ""): item for item in prev_entries if isinstance(item, dict)}

    rows: list[dict[str, Any]] = []
    warnings: list[str] = []

    for cur in current.get("entries") or []:
        if not isinstance(cur, dict):
            continue
        key = str(cur.get("key") or cur.get("zip_name") or "kernel")
        prev = prev_by_key.get(key)
        if prev is None and len(prev_entries) == 1 and len(current.get("entries") or []) == 1:
            candidate = prev_entries[0]
            if isinstance(candidate, dict):
                prev = candidate
        if prev is None:
            continue

        cur_img = int(cur.get("image_size_bytes") or 0)
        prev_img = int(prev.get("image_size_bytes") or 0)
        img_delta = cur_img - prev_img if (cur_img > 0 and prev_img > 0) else 0

        cur_zip = int(cur.get("zip_size_bytes") or 0)
        prev_zip = int(prev.get("zip_size_bytes") or 0)
        zip_delta = cur_zip - prev_zip if (cur_zip > 0 and prev_zip > 0) else 0

        cur_mod = int(cur.get("modules_count") or 0)
        prev_mod = int(prev.get("modules_count") or 0)
        mod_delta = cur_mod - prev_mod

        cur_dtb = int(cur.get("dtbs_count") or 0)
        prev_dtb = int(prev.get("dtbs_count") or 0)
        dtb_delta = cur_dtb - prev_dtb

        kmi_diff = check_kmi_symvers.compare_kmi_summaries(
            prev.get("kmi") if isinstance(prev.get("kmi"), dict) else None,
            cur.get("kmi") if isinstance(cur.get("kmi"), dict) else None,
        )

        entry_warnings: list[str] = []
        if cur_img > 0 and prev_img > 0 and abs(img_delta) >= IMAGE_DELTA_WARN_BYTES:
            entry_warnings.append(f"Image size changed by {_fmt_signed_mib(img_delta)}")
        if cur_zip > 0 and prev_zip > 0 and abs(zip_delta) >= ZIP_DELTA_WARN_BYTES:
            entry_warnings.append(f"ZIP size changed by {_fmt_signed_mib(zip_delta)}")
        if prev_mod > 0 and mod_delta < 0:
            entry_warnings.append(f"Modules dropped ({prev_mod} -> {cur_mod})")
        if prev.get("cfi") == "y" and cur.get("cfi") == "n":
            entry_warnings.append("CFI disabled (y -> n)")
        lto_rank = {"none": 0, "thin": 1, "full": 2}
        if (
            prev.get("lto") in lto_rank
            and cur.get("lto") in lto_rank
            and lto_rank[cur["lto"]] < lto_rank[prev["lto"]]
        ):
            entry_warnings.append(f"LTO downgraded ({prev['lto']} -> {cur['lto']})")
        entry_warnings.extend(kmi_diff.get("warnings") or [])

        cur_tracked = cur.get("tracked") if isinstance(cur.get("tracked"), dict) else {}
        prev_tracked = prev.get("tracked") if isinstance(prev.get("tracked"), dict) else {}
        cfg_changes: list[str] = []
        for sym in sorted(set(cur_tracked) | set(prev_tracked)):
            old_v = prev_tracked.get(sym)
            new_v = cur_tracked.get(sym)
            if old_v == new_v:
                continue
            if old_v is None:
                cfg_changes.append(f"+CONFIG_{sym}={new_v}")
            elif new_v is None:
                cfg_changes.append(f"-CONFIG_{sym} (was {old_v})")
            else:
                cfg_changes.append(f"CONFIG_{sym}: {old_v} -> {new_v}")

        same_target = str(prev.get("key") or "") == key
        for sym in CRITICAL_TRACKED_KEYS:
            if not same_target and sym in MANAGER_SCOPED_KEYS:
                continue
            old_v = prev_tracked.get(sym)
            new_v = cur_tracked.get(sym)
            if old_v in {"y", "m"} and new_v not in {"y", "m"}:
                entry_warnings.append(f"Feature dropped: CONFIG_{sym} (was {old_v})")

        warnings.extend(f"`{key}`: {w}" for w in entry_warnings)
        rows.append(
            {
                "key": key,
                "zip_name": str(cur.get("zip_name") or ""),
                "cur_img": cur_img,
                "prev_img": prev_img,
                "img_delta": img_delta,
                "cur_zip": cur_zip,
                "prev_zip": prev_zip,
                "zip_delta": zip_delta,
                "cur_mod": cur_mod,
                "prev_mod": prev_mod,
                "mod_delta": mod_delta,
                "cur_dtb": cur_dtb,
                "prev_dtb": prev_dtb,
                "dtb_delta": dtb_delta,
                "kmi_diff": kmi_diff,
                "cfg_changes": cfg_changes,
                "warnings": entry_warnings,
            }
        )

    return {
        "previous_tag": previous_tag,
        "rows": rows,
        "warnings": warnings,
    }


def _format_kmi_cell(kmi_diff: dict[str, Any] | None) -> str:
    if not isinstance(kmi_diff, dict) or not kmi_diff.get("has_data"):
        return "n/a"
    cur_st = str(kmi_diff.get("cur_status") or "n/a").upper()
    prev_st = str(kmi_diff.get("prev_status") or "").upper()
    label = f"**{cur_st}**" if cur_st == "MISMATCH" else f"`{cur_st}`"
    if prev_st and prev_st != cur_st:
        label = f"`{prev_st}` -> {label}"
    details: list[str] = []
    if kmi_diff.get("cur_changed") or kmi_diff.get("cur_removed"):
        details.append(f"{kmi_diff['cur_changed']} CRC / {kmi_diff['cur_removed']} rm")
    elif kmi_diff.get("base_symbols_delta"):
        details.append(f"{_fmt_signed_int(int(kmi_diff['base_symbols_delta']))} syms")
    elif kmi_diff.get("digest_changed"):
        details.append(f"`{kmi_diff['cur_digest'][:8]}`")
    return f"{label} ({', '.join(details)})" if details else label


def render_diff_markdown(
    diff: dict[str, Any],
    *,
    changelog: dict[str, Any] | None = None,
) -> str:
    rows = diff.get("rows") or []
    prev_tag = str(diff.get("previous_tag") or "previous")
    changelog_md = render_changelog_markdown(changelog, prev_tag)
    if not rows and not changelog_md:
        return ""
    lines = [f"### Diff vs Previous Release (`{prev_tag}`)", ""]
    warnings = diff.get("warnings") or []
    if warnings:
        lines.append("> [!WARNING]")
        for item in warnings:
            lines.append(f"> - Regression alert — {item}")
        lines.append("")

    if rows:
        has_zip = any(int(r.get("cur_zip") or 0) > 0 for r in rows)
        has_kmi = any(isinstance(r.get("kmi_diff"), dict) and r["kmi_diff"].get("has_data") for r in rows)
        header = ["Target", "Image Size"]
        if has_zip:
            header.append("ZIP Size")
        header.extend(["Modules", "DTBs"])
        if has_kmi:
            header.append("KMI / ABI")
        header.append("Key `.config` Changes")
        lines.append("| " + " | ".join(header) + " |")
        lines.append("| " + " | ".join("---" for _ in header) + " |")
        for row in rows:
            if row["cur_img"] > 0 and row["prev_img"] > 0:
                img_cell = f"`{_fmt_mib(row['cur_img'])}` (`{_fmt_signed_mib(row['img_delta'])}`)"
            elif row["cur_img"] > 0:
                img_cell = f"`{_fmt_mib(row['cur_img'])}`"
            else:
                img_cell = "n/a"
            mod_cell = (
                f"`{row['cur_mod']}` (`{_fmt_signed_int(row['mod_delta'])}`)"
                if (row["cur_mod"] > 0 or row["prev_mod"] > 0)
                else "n/a"
            )
            dtb_cell = (
                f"`{row['cur_dtb']}` (`{_fmt_signed_int(row['dtb_delta'])}`)"
                if (row["cur_dtb"] > 0 or row["prev_dtb"] > 0)
                else "n/a"
            )
            changes = row["cfg_changes"]
            if changes:
                shown = ", ".join(f"`{c}`" for c in changes[:6])
                if len(changes) > 6:
                    shown += f" (+{len(changes) - 6} more)"
                cfg_cell = shown
            else:
                cfg_cell = "No tracked changes"
            cells = [f"`{row['key']}`", img_cell]
            if has_zip:
                cur_z = int(row.get("cur_zip") or 0)
                prev_z = int(row.get("prev_zip") or 0)
                if cur_z > 0 and prev_z > 0:
                    cells.append(f"`{_fmt_mib(cur_z)}` (`{_fmt_signed_mib(int(row.get('zip_delta') or 0))}`)")
                elif cur_z > 0:
                    cells.append(f"`{_fmt_mib(cur_z)}`")
                else:
                    cells.append("n/a")
            cells.extend([mod_cell, dtb_cell])
            if has_kmi:
                cells.append(_format_kmi_cell(row.get("kmi_diff")))
            cells.append(cfg_cell)
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
    if changelog_md:
        lines.append(changelog_md.rstrip("\n"))
        lines.append("")
    return "\n".join(lines)


def render_admin_summary(diff: dict[str, Any]) -> str:
    """Render a compact, zero-emoji plain-text regression guard summary for admin DMs."""
    rows = diff.get("rows") or []
    if not rows:
        return ""
    prev_tag = str(diff.get("previous_tag") or "previous")
    lines = [f"Regression guard vs {prev_tag}:"]
    for row in rows[:4]:
        parts: list[str] = []
        cur_img = int(row.get("cur_img") or 0)
        prev_img = int(row.get("prev_img") or 0)
        if cur_img > 0 and prev_img > 0:
            parts.append(f"Image {_fmt_mib(cur_img)} ({_fmt_signed_mib(int(row.get('img_delta') or 0))})")
        elif cur_img > 0:
            parts.append(f"Image {_fmt_mib(cur_img)}")
        cur_zip = int(row.get("cur_zip") or 0)
        prev_zip = int(row.get("prev_zip") or 0)
        if cur_zip > 0 and prev_zip > 0:
            parts.append(f"ZIP {_fmt_mib(cur_zip)} ({_fmt_signed_mib(int(row.get('zip_delta') or 0))})")
        elif cur_zip > 0:
            parts.append(f"ZIP {_fmt_mib(cur_zip)}")
        kmi_diff = row.get("kmi_diff")
        if isinstance(kmi_diff, dict) and kmi_diff.get("has_data"):
            cur_st = str(kmi_diff.get("cur_status") or "n/a").upper()
            prev_st = str(kmi_diff.get("prev_status") or "").upper()
            kmi_str = f"KMI {prev_st}->{cur_st}" if (prev_st and prev_st != cur_st) else f"KMI {cur_st}"
            if kmi_diff.get("cur_changed") or kmi_diff.get("cur_removed"):
                kmi_str += f" ({kmi_diff['cur_changed']}ch/{kmi_diff['cur_removed']}rm)"
            parts.append(kmi_str)
        changes = row.get("cfg_changes") or []
        added = sum(1 for c in changes if str(c).startswith("+"))
        removed = sum(1 for c in changes if str(c).startswith("-"))
        modified = len(changes) - added - removed
        if changes:
            cfg_bits: list[str] = []
            if added:
                cfg_bits.append(f"+{added}")
            if removed:
                cfg_bits.append(f"-{removed}")
            if modified:
                cfg_bits.append(f"~{modified}")
            parts.append(f"Config {'/'.join(cfg_bits)}")
        else:
            parts.append("Config unchanged")
        lines.append(f"- {row['key']}: {' | '.join(parts)}")
    if len(rows) > 4:
        lines.append(f"- (+{len(rows) - 4} more target(s))")

    warnings = diff.get("warnings") or []
    for item in warnings[:4]:
        clean = str(item).replace("`", "").strip()
        lines.append(f"WARN: {clean}")
    if len(warnings) > 4:
        lines.append(f"WARN: (+{len(warnings) - 4} more alert(s))")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts-dir", type=Path, required=True, help="Downloaded workflow artifacts directory")
    parser.add_argument("--repository", required=True, help="GitHub repository (owner/repo)")
    parser.add_argument("--current-tag", default="", help="Tag being created (excluded from previous lookup)")
    parser.add_argument("--markdown-out", type=Path, default=None, help="Output Markdown diff file")
    parser.add_argument("--admin-summary-out", type=Path, default=None, help="Optional compact plain-text summary for admin DM")
    parser.add_argument("--step-summary", type=Path, default=None, help="Optional GITHUB_STEP_SUMMARY path")
    args = parser.parse_args(argv)

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    current = collect_audit_snapshot(args.artifacts_dir)
    md = ""
    admin_summary = ""
    warnings: list[str] = []
    if current.get("entries") and current.get("source"):
        prev = find_previous_release_audit(
            args.repository,
            device=str(current.get("device") or ""),
            source=str(current.get("source") or ""),
            current_tag=args.current_tag,
            token=token,
        )
        if prev is not None:
            prev_tag, prev_snapshot = prev
            diff = diff_snapshots(current, prev_snapshot, prev_tag)
            warnings = list(diff.get("warnings") or [])
            admin_summary = render_admin_summary(diff)
            changelog = fetch_inter_release_changelog(
                str(current.get("kernel_repo") or prev_snapshot.get("kernel_repo") or ""),
                str(prev_snapshot.get("kernel_commit") or ""),
                str(current.get("kernel_commit") or ""),
                token=token,
            )
            md = render_diff_markdown(diff, changelog=changelog)

    if args.markdown_out is not None:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(md, encoding="utf-8")
    if args.admin_summary_out is not None:
        args.admin_summary_out.parent.mkdir(parents=True, exist_ok=True)
        args.admin_summary_out.write_text(admin_summary, encoding="utf-8")
    if args.step_summary is not None and md:
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write("\n" + md)
    for item in warnings:
        print(f"::warning::Regression guard: {str(item).replace('`', '')}")
    if md:
        print(f"Computed release audit diff ({len(md.splitlines())} lines)")
    else:
        print("No previous audited release found for diff comparison")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
