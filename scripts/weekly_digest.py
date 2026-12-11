#!/usr/bin/env python3
"""Generate and optionally post a Weekly Kernel & Upstream Digest to Telegram."""

from __future__ import annotations

import argparse
import datetime as dt
import html
import http.client
import json
import os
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

import gh_http  # noqa: E402

USER_AGENT = "kernel-builder-weekly-digest"
DEFAULT_SOURCES_JSON = ROOT / "config" / "sources.json"
DEFAULT_MANAGERS_JSON = ROOT / "config" / "managers.json"
DEFAULT_PATCH_JSON = ROOT / "config" / "patch.json"

PZQQT_TRACKED_BRANCHES: tuple[tuple[str, str, str], ...] = (
    ("Bouquet", "Pzqqt/android_kernel_xiaomi_marble", "bouquet_ci"),
    ("Melt / Glow", "Pzqqt/android_kernel_xiaomi_marble", "melt-rebase-4LazyGoogle"),
)


def _fetch_json(url: str, *, token: str = "") -> Any:
    return gh_http.http_get_json(url, token=token, user_agent=USER_AGENT, timeout=20, retries=2)


def _parse_iso_dt(value: str) -> dt.datetime | None:
    s = str(value or "").strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        parsed = dt.datetime.fromisoformat(s)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except ValueError:
        return None


def _short_subject(msg: str, max_len: int = 68) -> str:
    first = str(msg or "").splitlines()[0].strip() if msg else ""
    if len(first) <= max_len:
        return first
    return first[: max_len - 1].rstrip() + "…"


def collect_weekly_releases(
    repo: str,
    *,
    since: dt.datetime,
    token: str = "",
    releases_fetcher: Callable[..., list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    fetcher = releases_fetcher or (
        lambda r: gh_http.fetch_github_releases(r, token=token, user_agent=USER_AGENT, per_page=50, max_pages=2)
    )
    try:
        raw_releases = fetcher(repo)
    except Exception as exc:
        print(f"::warning::Failed to fetch releases for {repo}: {exc}", file=sys.stderr)
        return []

    rows: list[dict[str, Any]] = []
    for rel in raw_releases:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        tag = str(rel.get("tag_name") or "").strip()
        if not tag or tag.lower() == "melt-seed":
            continue
        published = _parse_iso_dt(str(rel.get("published_at") or rel.get("created_at") or ""))
        if published is None or published < since:
            continue
        assets = rel.get("assets") if isinstance(rel.get("assets"), list) else []
        downloads = sum(int((a or {}).get("download_count") or 0) for a in assets if isinstance(a, dict))
        primary_zip = ""
        for a in assets:
            if not isinstance(a, dict):
                continue
            name = str(a.get("name") or "")
            if name.endswith(".zip") and not name.lower().startswith("restore-boot-"):
                primary_zip = name
                break
        rows.append(
            {
                "tag": tag,
                "title": str(rel.get("name") or tag).strip(),
                "date": published.strftime("%Y-%m-%d"),
                "url": str(rel.get("html_url") or f"https://github.com/{repo}/releases/tag/{tag}"),
                "downloads": downloads,
                "primary_zip": primary_zip,
            }
        )
    return rows


def collect_upstream_activity(
    sources: dict[str, Any],
    *,
    since: dt.datetime,
    token: str = "",
    json_getter: Callable[[str], Any] | None = None,
) -> list[dict[str, Any]]:
    getter = json_getter or (lambda u: _fetch_json(u, token=token))
    since_iso = since.strftime("%Y-%m-%dT%H:%M:%SZ")
    targets: list[tuple[str, str, str]] = []

    for key, entry in sources.items():
        if key == "custom" or not isinstance(entry, dict):
            continue
        display = str(entry.get("display") or key).strip()
        if entry.get("fetch") == "manifest":
            repo = str(entry.get("manifest_repo") or "").strip()
            ref = str(entry.get("manifest_ref") or "").strip()
        else:
            repo = str(entry.get("repo") or "").strip()
            ref = str(entry.get("ref") or "").strip()
        if repo and ref:
            targets.append((display, repo, ref))

    targets.extend(PZQQT_TRACKED_BRANCHES)

    rows: list[dict[str, Any]] = []
    for display, repo, ref in targets:
        url = (
            f"https://api.github.com/repos/{repo}/commits"
            f"?sha={urllib.parse.quote(ref, safe='')}"
            f"&since={urllib.parse.quote(since_iso, safe='')}"
            f"&per_page=10"
        )
        try:
            commits = getter(url)
            if not isinstance(commits, list):
                commits = []
            count = len(commits)
            top_sha = ""
            top_msg = ""
            if commits and isinstance(commits[0], dict):
                top_sha = str(commits[0].get("sha") or "")[:7]
                commit_obj = commits[0].get("commit") if isinstance(commits[0].get("commit"), dict) else {}
                top_msg = _short_subject(str(commit_obj.get("message") or ""))
            rows.append(
                {
                    "display": display,
                    "repo": repo,
                    "ref": ref,
                    "commits": count,
                    "capped": count >= 10,
                    "latest_sha": top_sha,
                    "latest_msg": top_msg,
                    "error": "",
                }
            )
        except Exception as exc:
            rows.append(
                {
                    "display": display,
                    "repo": repo,
                    "ref": ref,
                    "commits": 0,
                    "capped": False,
                    "latest_sha": "",
                    "latest_msg": "",
                    "error": str(exc)[:80],
                }
            )
    return rows


def collect_ecosystem_status(
    managers: dict[str, Any],
    patch_cfg: dict[str, Any],
    *,
    since: dt.datetime,
    token: str = "",
    json_getter: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    getter = json_getter or (lambda u: _fetch_json(u, token=token))
    since_iso = since.strftime("%Y-%m-%dT%H:%M:%SZ")
    mgr_rows: list[dict[str, Any]] = []

    for key, entry in managers.items():
        if key == "none" or not isinstance(entry, dict):
            continue
        repo = str(entry.get("repo") or "").strip()
        ref = str(entry.get("ref") or "main").strip()
        display = str(entry.get("display") or key).strip()
        if not repo:
            continue
        url = (
            f"https://api.github.com/repos/{repo}/commits"
            f"?sha={urllib.parse.quote(ref, safe='')}"
            f"&since={urllib.parse.quote(since_iso, safe='')}"
            f"&per_page=10"
        )
        try:
            commits = getter(url)
            if not isinstance(commits, list):
                commits = []
            top_sha = str(commits[0].get("sha") or "")[:7] if commits and isinstance(commits[0], dict) else ""
            mgr_rows.append(
                {
                    "key": key,
                    "display": display,
                    "commits": len(commits),
                    "capped": len(commits) >= 10,
                    "latest_sha": top_sha,
                }
            )
        except Exception:
            mgr_rows.append({"key": key, "display": display, "commits": 0, "capped": False, "latest_sha": ""})

    susfs_cfg = patch_cfg.get("susfs", {}) if isinstance(patch_cfg.get("susfs"), dict) else {}
    susfs_channels = susfs_cfg.get("channels", {}) if isinstance(susfs_cfg.get("channels"), dict) else {}
    susfs_stable = (
        susfs_channels.get("stable")
        if isinstance(susfs_channels.get("stable"), dict)
        else (susfs_cfg.get("stable") if isinstance(susfs_cfg.get("stable"), dict) else {})
    )
    susfs_ver = str(susfs_stable.get("version") or "").strip()
    if not susfs_ver:
        raw_ref = str(susfs_stable.get("ref") or "").strip()
        if not raw_ref and isinstance(susfs_stable.get("refs"), dict):
            for v in susfs_stable["refs"].values():
                if str(v or "").strip():
                    raw_ref = str(v).strip()
                    break
        susfs_ver = raw_ref[:8] if len(raw_ref) >= 12 else raw_ref

    nomount_cfg = patch_cfg.get("nomount", {}) if isinstance(patch_cfg.get("nomount"), dict) else {}
    nomount_channels = nomount_cfg.get("channels", {}) if isinstance(nomount_cfg.get("channels"), dict) else {}
    nomount_stable = (
        nomount_channels.get("stable")
        if isinstance(nomount_channels.get("stable"), dict)
        else (nomount_cfg.get("stable") if isinstance(nomount_cfg.get("stable"), dict) else {})
    )
    nomount_ver = str(nomount_stable.get("ref") or "").strip()

    return {
        "managers": mgr_rows,
        "susfs_stable": susfs_ver,
        "nomount_stable": nomount_ver,
    }


def render_telegram_html(
    *,
    repo: str,
    since: dt.datetime,
    now: dt.datetime,
    releases: list[dict[str, Any]],
    upstream: list[dict[str, Any]],
    ecosystem: dict[str, Any],
    include_links: bool = False,
) -> str:
    esc = html.escape
    period = f"{since.strftime('%d %b')} – {now.strftime('%d %b %Y')}"
    lines = [f"🗞 <b>Weekly Kernel Digest</b> ({esc(period)})", ""]

    # 1. Releases this week
    if releases:
        total_dl = sum(int(r.get("downloads") or 0) for r in releases)
        dl_note = f" · ↓ {total_dl} downloads" if total_dl > 0 else ""
        lines.append(f"📦 <b>Releases Minggu Ini ({len(releases)}{esc(dl_note)})</b>")
        for r in releases[:8]:
            title = esc(str(r.get("title") or r.get("tag") or ""))
            url = esc(str(r.get("url") or ""))
            date_s = esc(str(r.get("date") or ""))
            if include_links and url:
                lines.append(f"• <a href=\"{url}\">{title}</a> ({date_s})")
            else:
                lines.append(f"• <b>{title}</b> ({date_s})")
        if len(releases) > 8:
            lines.append(f"• …dan {len(releases) - 8} release lainnya")
    else:
        lines.append("📦 <b>Releases Minggu Ini</b>: belum ada rilis baru minggu ini.")
    lines.append("")

    # 2. Upstream ROM tree commits
    active = [u for u in upstream if int(u.get("commits") or 0) > 0]
    lines.append("🔥 <b>Aktivitas Upstream Kernel</b>")
    if active:
        active.sort(key=lambda x: (-int(x.get("commits") or 0), str(x.get("display") or "")))
        for u in active[:8]:
            cnt = f"{u['commits']}+" if u.get("capped") else str(u["commits"])
            head_note = f" — <code>{esc(u['latest_sha'])}</code> {esc(u['latest_msg'])}" if u.get("latest_sha") else ""
            lines.append(f"• <b>{esc(u['display'])}</b>: {cnt} commit baru{head_note}")
    else:
        lines.append("• Minggu tenang — belum ada commit baru di tree ROM terpantau.")
    lines.append("")

    # 3. Root managers & patch ecosystem
    lines.append("🛡️ <b>Root Managers &amp; Patches</b>")
    active_mgrs = [m for m in ecosystem.get("managers", []) if int(m.get("commits") or 0) > 0]
    if active_mgrs:
        parts = [
            f"{esc(m['display'])} ({m['commits']}{'+' if m.get('capped') else ''} commit)"
            for m in active_mgrs
        ]
        lines.append("• Update minggu ini: " + ", ".join(parts))
    else:
        lines.append("• Semua root manager stabil (tidak ada commit baru minggu ini).")
    pins = []
    if ecosystem.get("susfs_stable"):
        pins.append(f"SUSFS stable <code>{esc(ecosystem['susfs_stable'])}</code>")
    if ecosystem.get("nomount_stable"):
        pins.append(f"NoMount <code>{esc(ecosystem['nomount_stable'])}</code>")
    if pins:
        lines.append("• Pin aktif: " + " · ".join(pins))

    lines.extend(["", "#weekly #digest #marble"])
    out: list[str] = []
    used_u16 = 0
    for line in lines:
        cost = (len(line.encode("utf-16-le")) // 2) + (1 if out else 0)
        if used_u16 + cost > 3950:
            break
        out.append(line)
        used_u16 += cost
    return "\n".join(out)


def render_markdown_summary(
    *,
    repo: str,
    since: dt.datetime,
    now: dt.datetime,
    releases: list[dict[str, Any]],
    upstream: list[dict[str, Any]],
    ecosystem: dict[str, Any],
) -> str:
    period = f"{since.strftime('%Y-%m-%d')} to {now.strftime('%Y-%m-%d')} UTC"
    lines = [f"## Weekly Kernel Digest ({period})", ""]
    lines.append(f"### Releases ({len(releases)})")
    lines.append("")
    if releases:
        lines.append("| Date | Release | Primary ZIP | Downloads |")
        lines.append("| --- | --- | --- | --- |")
        for r in releases:
            lines.append(
                f"| `{r['date']}` | [{r['title']}]({r['url']}) | `{r['primary_zip'] or '-'}` | {r['downloads']} |"
            )
    else:
        lines.append("No public releases published in this period.")
    lines.extend(["", "### Upstream Kernel Activity", "", "| ROM Tree | Repo / Branch | Commits | Latest |", "| --- | --- | --- | --- |"])
    for u in upstream:
        cnt = f"{u['commits']}+" if u.get("capped") else str(u["commits"])
        latest = f"`{u['latest_sha']}` {u['latest_msg']}" if u.get("latest_sha") else (f"⚠️ {u['error']}" if u.get("error") else "—")
        lines.append(f"| {u['display']} | `{u['repo']}@{u['ref']}` | {cnt} | {latest} |")
    lines.extend(["", f"SUSFS stable pin: `{ecosystem.get('susfs_stable') or '-'}` · NoMount stable pin: `{ecosystem.get('nomount_stable') or '-'}`", ""])
    return "\n".join(lines)


def send_digest_telegram(
    token: str,
    chat_ids_raw: str,
    html_text: str,
    *,
    repo: str,
    hub_url: str = "",
    default_topic: str = "",
    include_buttons: bool = False,
) -> int:
    token = (token or "").strip()
    if not token or not (chat_ids_raw or "").strip():
        return 0
    row: list[dict[str, str]] = []
    if include_buttons:
        if repo and "/" in repo:
            row.append({"text": "📦 Releases", "url": f"https://github.com/{repo.strip('/')}/releases"})
        if hub_url.strip().startswith("https://"):
            row.append({"text": "🌐 Hub", "url": hub_url.strip()})
    reply_markup = json.dumps({"inline_keyboard": [row]}, separators=(",", ":")) if row else ""

    targets = gh_http.parse_telegram_targets(chat_ids_raw, default_topic)
    sent = 0
    for chat_id, topic in targets:
        fields: dict[str, str] = {
            "chat_id": chat_id,
            "parse_mode": "HTML",
            "text": html_text,
            "disable_web_page_preview": "true",
        }
        if topic:
            fields["message_thread_id"] = topic
        if reply_markup:
            fields["reply_markup"] = reply_markup
        payload = urllib.parse.urlencode(fields).encode("utf-8")
        last_exc: Exception | None = None
        for attempt in range(1, 3):
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{token}/sendMessage",
                data=payload,
                headers={"User-Agent": USER_AGENT},
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    if 200 <= getattr(resp, "status", 200) < 300:
                        sent += 1
                        last_exc = None
                        break
                    last_exc = RuntimeError(f"HTTP {getattr(resp, 'status', 0)}")
            except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(1.5)
        if last_exc is not None:
            print(f"::warning::Telegram weekly digest send failed: {last_exc}", file=sys.stderr)
    return sent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", "tekocheng/kernel-builder"))
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--sources-json", type=Path, default=DEFAULT_SOURCES_JSON)
    parser.add_argument("--managers-json", type=Path, default=DEFAULT_MANAGERS_JSON)
    parser.add_argument("--patch-json", type=Path, default=DEFAULT_PATCH_JSON)
    parser.add_argument("--step-summary", type=Path, default=None)
    parser.add_argument("--telegram-out", type=Path, default=None)
    parser.add_argument("--send-telegram", action="store_true")
    parser.add_argument("--target", choices=("channel", "admin"), default="channel")
    parser.add_argument("--hub-url", default=os.environ.get("KERNEL_HUB_URL", ""))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    days = max(1, min(30, args.days))
    now = dt.datetime.now(dt.timezone.utc)
    since = now - dt.timedelta(days=days)
    token = gh_http.env_github_token()

    sources = json.loads(args.sources_json.read_text(encoding="utf-8")) if args.sources_json.is_file() else {}
    managers = json.loads(args.managers_json.read_text(encoding="utf-8")) if args.managers_json.is_file() else {}
    patch_cfg = json.loads(args.patch_json.read_text(encoding="utf-8")) if args.patch_json.is_file() else {}

    releases = collect_weekly_releases(args.repository, since=since, token=token)
    upstream = collect_upstream_activity(sources, since=since, token=token)
    ecosystem = collect_ecosystem_status(managers, patch_cfg, since=since, token=token)

    md = render_markdown_summary(
        repo=args.repository, since=since, now=now, releases=releases, upstream=upstream, ecosystem=ecosystem
    )
    public_chat_ids = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    admin_chat_ids = os.environ.get("TELEGRAM_ADMIN_CHAT_ID", "").strip()
    pub_set = {c.lower() for c, _ in gh_http.parse_telegram_targets(public_chat_ids)}
    adm_set = {c.lower() for c, _ in gh_http.parse_telegram_targets(admin_chat_ids)}
    # Never allow GitHub links/buttons if target is channel, or if admin chat ID is unset or overlaps public channel.
    is_admin_target = args.target == "admin" and bool(adm_set) and adm_set.isdisjoint(pub_set)
    tg_html = render_telegram_html(
        repo=args.repository,
        since=since,
        now=now,
        releases=releases,
        upstream=upstream,
        ecosystem=ecosystem,
        include_links=is_admin_target,
    )

    if args.step_summary is not None:
        args.step_summary.parent.mkdir(parents=True, exist_ok=True)
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(md + "\n")

    if args.telegram_out is not None:
        args.telegram_out.parent.mkdir(parents=True, exist_ok=True)
        args.telegram_out.write_text(tg_html, encoding="utf-8")

    print(md)

    if args.send_telegram and not args.dry_run:
        bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if args.target == "admin":
            if not admin_chat_ids:
                print(
                    "::warning::Weekly digest skipped: --target admin requires TELEGRAM_ADMIN_CHAT_ID "
                    "(refusing to fall back to public TELEGRAM_CHAT_ID).",
                    file=sys.stderr,
                )
                return 0
            chat_ids = admin_chat_ids
            topic = ""
        else:
            chat_ids = public_chat_ids
            topic = os.environ.get("TELEGRAM_TOPIC_ID", "").strip()
        sent = send_digest_telegram(
            bot_token,
            chat_ids,
            tg_html,
            repo=args.repository,
            hub_url=args.hub_url,
            default_topic=topic,
            include_buttons=is_admin_target,
        )
        print(f"Weekly digest sent to {sent} Telegram chat(s).")
    elif args.dry_run:
        print("Dry-run enabled; skipped Telegram delivery.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
