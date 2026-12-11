#!/usr/bin/env python3
"""Generate structured Markdown release notes from downloaded workflow artifacts."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANAGERS_JSON = ROOT / "config" / "managers.json"

try:
    from scripts.diff_release_audit import (
        collect_audit_snapshot,
        collect_reproduce_snapshot,
        encode_marker,
    )
except ImportError:  # pragma: no cover - direct script invocation
    import sys

    sys.path.insert(0, str(ROOT))
    from scripts.diff_release_audit import (
        collect_audit_snapshot,
        collect_reproduce_snapshot,
        encode_marker,
    )


def _fmt_mib(size_bytes: int) -> str:
    return f"{size_bytes / (1024 * 1024):.2f} MiB"


def _short_commit(raw: str) -> str:
    text = (raw or "").strip()
    if not text or text == "unknown":
        return text or "n/a"
    if "," in text or "=" in text:
        parts: list[str] = []
        for item in text.split(","):
            item = item.strip()
            if not item:
                continue
            if "=" in item:
                k, _, v = item.partition("=")
                v = v.strip()
                if re.fullmatch(r"[0-9a-fA-F]{12,40}", v):
                    v = v[:12]
                parts.append(f"{k.strip()}={v}")
            else:
                parts.append(item[:12] if re.fullmatch(r"[0-9a-fA-F]{12,40}", item) else item)
        return ", ".join(parts)
    if re.fullmatch(r"[0-9a-fA-F]{12,40}", text):
        return text[:12]
    return text


def _parse_susfs_ver(raw: str) -> str:
    match = re.search(r'"([^"]+)"', raw or "")
    return match.group(1) if match else (raw or "").strip()


_VERSION_TOKEN_RE = re.compile(r"(?:^|[-_ ])(v\d+(?:\.\d+)*)(?=$|[-_ ])", re.IGNORECASE)


def _format_standard_source_label(source: dict) -> str:
    key = str(source.get("key") or "").strip().lower()
    if key in {"aospa-shadedark", "aospa"}:
        return "AOSPA"
    if key:
        return key
    display = str(source.get("display") or "").strip()
    if display.lower() == "aospa":
        return "AOSPA"
    return display.lower() or "kernel"


def _format_standard_manager_label(manager: dict) -> str:
    raw_key = str(manager.get("key") or "").strip().lower()
    parts = [p.strip() for p in raw_key.split(",") if p.strip() and p.strip() != "none"]
    if len(parts) > 1:
        return "multi"
    if len(parts) == 1:
        return parts[0]
    return "stock"


def _title_for_standard_manifest(data: dict) -> tuple[str, str, str]:
    device = str((data.get("device") or {}).get("key") or "marble").strip().lower() or "marble"
    source = _format_standard_source_label(data.get("source") or {})
    manager = _format_standard_manager_label(data.get("manager") or {})
    return device, source, manager


def _title_for_pzqqt_manifest(data: dict) -> str:
    variant = str(data.get("variant_label") or "").strip()
    if not variant:
        zip_name = str(data.get("zip_name") or "")
        variant = "Melt" if zip_name.lower().startswith(("melt", "glow")) else "Bouquet"
    else:
        variant = variant[:1].upper() + variant[1:].lower()
    device = str(data.get("device") or "marble").strip().lower() or "marble"
    uname = str(data.get("kernel_release") or "")
    match = _VERSION_TOKEN_RE.search(uname)
    if match:
        ver = match.group(1).lower()
        return f"{variant}-{device}-{ver}-ci"
    return f"{variant}-{device}-ci"


def generate_release_title(artifacts_dir: Path, *, fallback: str = "") -> str:
    """Derive a concise release title from build-manifest.json / pzqqt-manifest.json."""
    std_manifests = sorted(artifacts_dir.rglob("build-manifest.json"))
    pzqqt_manifests = sorted(artifacts_dir.rglob("pzqqt-manifest.json"))

    titles: list[str] = []
    if std_manifests:
        entries = [_title_for_standard_manifest(json.loads(p.read_text(encoding="utf-8"))) for p in std_manifests]
        devices = list(dict.fromkeys(d for d, _, _ in entries))
        sources = list(dict.fromkeys(s for _, s, _ in entries))
        managers = list(dict.fromkeys(m for _, _, m in entries))
        if len(entries) == 1:
            d, s, m = entries[0]
            titles.append(f"{d}-{s}-{m}")
        elif len(devices) == 1 and len(sources) == 1:
            mgr = managers[0] if len(managers) == 1 else "multi"
            titles.append(f"{devices[0]}-{sources[0]}-{mgr}")
        elif len(devices) == 1 and len(managers) == 1:
            src_part = "+".join(sources) if len(sources) <= 3 else "multi"
            titles.append(f"{devices[0]}-{src_part}-{managers[0]}")
        else:
            for d, s, m in entries:
                t = f"{d}-{s}-{m}"
                if t not in titles:
                    titles.append(t)

    for path in pzqqt_manifests:
        t = _title_for_pzqqt_manifest(json.loads(path.read_text(encoding="utf-8")))
        if t not in titles:
            titles.append(t)

    if titles:
        return " / ".join(titles)
    return fallback.strip()


def _md_escape(value: str) -> str:
    return (value or "").replace("|", "\\|").replace("\n", " ").strip()


def _render_changelog_lines(raw_commits: object) -> list[str]:
    if not isinstance(raw_commits, list):
        return []
    commits = [str(item).strip() for item in raw_commits if str(item).strip()]
    if not commits:
        return []
    lines = ["<details>", f"<summary>Recent kernel commits ({len(commits)})</summary>", ""]
    for entry in commits[:8]:
        sha, sep, subject = entry.partition(" ")
        if sep and re.fullmatch(r"[0-9a-fA-F]{7,40}", sha):
            lines.append(f"- `{sha}` {subject}")
        else:
            lines.append(f"- {entry}")
    lines.extend(["", "</details>", ""])
    return lines


def _manager_apk_links(managers_cfg: dict, keys_raw: str) -> list[str]:
    links: list[str] = []
    seen: set[str] = set()
    for token in re.split(r"[,\s]+", keys_raw or ""):
        name = token.strip().lower()
        if not name or name == "none":
            continue
        matched_key = next(
            (k for k, v in managers_cfg.items() if k == name or name in v.get("aliases", [])),
            None,
        )
        if not matched_key or matched_key in seen or matched_key == "none":
            continue
        seen.add(matched_key)
        entry = managers_cfg[matched_key]
        url = entry.get("apk") or (f"https://github.com/{entry['repo']}/releases" if entry.get("repo") else "")
        if url:
            links.append(f"[{entry.get('display', matched_key)}]({url})")
    return links


def _render_standard_section(manifest: dict, managers_cfg: dict) -> list[str]:
    device = manifest.get("device", {})
    source = manifest.get("source", {})
    manager = manifest.get("manager", {})
    features = manifest.get("features", {})
    compiler = manifest.get("toolchain", {})
    build = manifest.get("build", {})
    artifacts = manifest.get("artifacts", [])

    zip_entry = next((a for a in artifacts if str(a.get("name", "")).endswith(".zip")), None)
    zip_name = str(zip_entry.get("name", "kernel.zip")) if zip_entry else "kernel.zip"
    zip_size = _fmt_mib(int(zip_entry.get("size_bytes", 0))) if zip_entry else "n/a"
    zip_sha = str(zip_entry.get("sha256", "n/a")) if zip_entry else "n/a"

    kernel_repo = source.get("repository") or source.get("manifest_repository") or "n/a"
    kernel_rev = source.get("requested_revision") or source.get("manifest_revision") or "n/a"
    kernel_commit = _short_commit(str(source.get("commit", "")))
    uname_rel = str(build.get("kernel_release", "")).strip() or "n/a"

    mgr_key = str(manager.get("key", "none"))
    if mgr_key == "none":
        mgr_cell = "None (stock)"
    else:
        mgr_commit = _short_commit(str(manager.get("commit", "")))
        mgr_ver = str(manager.get("version", "")).strip()
        mgr_meta = f"`{mgr_commit}`" + (f" · ver `{mgr_ver}`" if mgr_ver else "")
        mgr_cell = f"{manager.get('display', mgr_key)} ({mgr_meta})"
        apk_links = _manager_apk_links(managers_cfg, mgr_key)
        if apk_links:
            mgr_cell += f" · APK: {', '.join(apk_links)}"

    if features.get("susfs"):
        s_parts = [f"`{features.get('susfs_branch', 'enabled')}`"]
        s_ver = _parse_susfs_ver(str(features.get("susfs_version", "")))
        if s_ver:
            s_parts.append(f"`{s_ver}`")
        s_commit = _short_commit(str(features.get("susfs_commit", "")))
        if s_commit and s_commit != "n/a":
            s_parts.append(f"(`{s_commit}`)")
        susfs_cell = " · ".join(s_parts)
    else:
        susfs_cell = "disabled"

    extras: list[str] = []
    if features.get("nomount"):
        extras.append(f"NoMount (`{features.get('nomount_revision', 'enabled')}`)")
    if features.get("droidspaces"):
        extras.append(f"Droidspaces (`{features.get('droidspaces_version') or 'enabled'}`)")
    if build.get("extra_kconfig"):
        ek_text = f"Extra Kconfig (`{build['extra_kconfig']}`"
        if build.get("extra_kconfig_status"):
            ek_text += f", {build['extra_kconfig_status']}"
        ek_text += ")"
        extras.append(ek_text)
    if build.get("custom_patches"):
        patches_str = ", ".join(f"`{p}`" for p in build["custom_patches"])
        extras.append(f"Patches ({patches_str})")
    extras_cell = " · ".join(extras) if extras else "none"

    menu_variants = str(build.get("menu_variants", "")).strip()
    scope_label = "image-menu" if menu_variants else str(build.get("scope", "n/a"))
    rows = [
        ("Device", f"`{device.get('key', 'marble')}` (`{device.get('name1', 'marble')}` / `{device.get('name2', 'marblein')}`)"),
        ("Target ROM", f"{source.get('display', 'Kernel')} — {source.get('rom', 'AOSP / LineageOS')}"),
        ("Kernel Source", f"`{kernel_repo}@{kernel_rev}` (`{kernel_commit}`)"),
        ("Kernel `uname`", f"`{uname_rel}`"),
        ("Scope & LTO", f"`{scope_label}` · `lto={build.get('lto', 'n/a')}` · toolchain `{compiler.get('name', 'n/a')}`"),
        ("Root Manager", mgr_cell),
        ("SUSFS", susfs_cell),
        ("Extra Patches", extras_cell),
        ("ZIP & SHA-256", f"`{zip_size}` · `{zip_sha}`"),
    ]
    audit = build.get("audit") if isinstance(build.get("audit"), dict) else {}
    if audit.get("summary"):
        rows.insert(-1, ("Kernel Audit", str(audit["summary"])))
    stats = build.get("stats") if isinstance(build.get("stats"), dict) else {}
    if stats.get("summary"):
        rows.insert(-1, ("Build Stats", str(stats["summary"])))
    kmi = build.get("kmi") if isinstance(build.get("kmi"), dict) else {}
    if kmi.get("summary") and kmi.get("status") != "skipped":
        rows.insert(-1, ("KMI Check", str(kmi["summary"])))
    boot_entry = next((a for a in artifacts if str(a.get("name", "")).endswith(".img")), None)
    if boot_entry is not None:
        rows.append(
            (
                "Fastboot `boot.img`",
                f"`{boot_entry.get('name', 'boot.img')}` (`{_fmt_mib(int(boot_entry.get('size_bytes', 0)))}`, GKI v4) · `{boot_entry.get('sha256', 'n/a')}`",
            )
        )

    lines = [f"### `{zip_name}`", ""]
    if menu_variants:
        lines.append(f"> Interactive volume-key menu ZIP containing Stock `Image` plus {menu_variants}.")
        lines.append("")
    lines.extend(["| Field | Value |", "| --- | --- |"])
    for field, val in rows:
        lines.append(f"| **{field}** | {_md_escape(val)} |")
    if menu_variants:
        lines.extend(
            [
                "",
                "**Flashing (`image-menu`):** Flash in recovery or a kernel flasher app. Press **Vol+** to pick the shown manager/SUSFS option, **Vol-** to skip to the next option, or wait 20 s to install the stock kernel.",
            ]
        )
    if boot_entry is not None:
        lines.extend(
            [
                "",
                "> **Fastboot `boot.img` note:** Built as an AOSP GKI v4 header-only boot image (no ramdisk; suitable for GKI 2.0 devices such as `marble`). For daily flashing across different ROMs, the AnyKernel3 ZIP above is still recommended because it preserves your ROM's original boot header metadata.",
            ]
        )
    changelog_lines = _render_changelog_lines(source.get("changelog"))
    if changelog_lines:
        lines.append("")
        lines.extend(changelog_lines)
    else:
        lines.append("")
    return lines


def _render_pzqqt_section(manifest: dict, managers_cfg: dict) -> list[str]:
    variant_label = str(manifest.get("variant_label", "Pzqqt"))
    rom = str(manifest.get("rom", "AOSP"))
    zip_name = str(manifest.get("zip_name", "kernel.zip"))
    zip_size = _fmt_mib(int(manifest.get("zip_size_bytes", 0)))
    zip_sha = str(manifest.get("zip_sha256", "n/a"))
    uname_rel = str(manifest.get("kernel_release", "")).strip() or "n/a"

    ksu_repo = str(manifest.get("ksu_repo", "tiann/KernelSU"))
    ksu_ref = str(manifest.get("ksu_ref", "main"))
    ksu_commit = _short_commit(str(manifest.get("ksu_commit", "")))
    ksu_ver = str(manifest.get("ksu_version", "")).strip()
    ksu_meta = f"`{ksu_commit}`" + (f" · ver `{ksu_ver}`" if ksu_ver else "")
    ksu_cell = f"`{ksu_repo}@{ksu_ref}` ({ksu_meta})"
    ksu_susfs = _short_commit(str(manifest.get("ksu_susfs_commit", "")))
    ksu_susfs_ver = str(manifest.get("ksu_susfs_version", "")).strip()
    if manifest.get("susfs_included") and ((ksu_susfs and ksu_susfs != "n/a") or ksu_susfs_ver):
        pin_bits = []
        if ksu_susfs and ksu_susfs != "n/a":
            pin_bits.append(f"`{ksu_susfs}`")
        if ksu_susfs_ver:
            pin_bits.append(f"ver `{ksu_susfs_ver}`")
        ksu_cell += f" · +SUSFS pin {' · '.join(pin_bits)}"
    apk_links = _manager_apk_links(managers_cfg, "kernelsu")
    if apk_links and ksu_repo.lower() == "tiann/kernelsu":
        ksu_cell += f" · APK: {', '.join(apk_links)}"

    if manifest.get("susfs_included"):
        s_parts = [f"`{manifest.get('susfs_channel') or 'enabled'}`", f"`{manifest.get('susfs_branch', 'gki-android12-5.10')}`"]
        if manifest.get("susfs_version"):
            s_parts.append(f"`{manifest['susfs_version']}`")
        if manifest.get("susfs_commit"):
            s_parts.append(f"(`{_short_commit(str(manifest['susfs_commit']))}`)")
        susfs_cell = " · ".join(s_parts)
    else:
        susfs_cell = "disabled"

    ak3_cell = f"`{manifest.get('ak3_repo', '')}@{manifest.get('ak3_ref', '')}`"
    melt_mode = str(manifest.get("melt_ak3_mode", ""))
    if variant_label.lower() == "melt" and melt_mode:
        ak3_cell += " (full modules + DTB)" if melt_mode == "marble-melt" else " (boot-image menu)"

    rows = [
        ("Variant & ROM", f"`{variant_label}` (**{rom}**)"),
        ("Kernel Source", f"`{manifest.get('kernel_repository', 'Pzqqt/android_kernel_xiaomi_marble')}@{manifest.get('kernel_ref', '')}` (`{manifest.get('short_sha') or 'n/a'}`)"),
        ("Kernel `uname`", f"`{uname_rel}`"),
        ("Root Manager", ksu_cell),
        ("SUSFS", susfs_cell),
        ("AnyKernel3", ak3_cell),
    ]
    if manifest.get("toolchain"):
        rows.insert(3, ("Toolchain", f"`{manifest['toolchain']}`"))
    if manifest.get("extra_kconfig"):
        ek_val = f"`{manifest['extra_kconfig']}`"
        if manifest.get("extra_kconfig_status"):
            ek_val += f" ({manifest['extra_kconfig_status']})"
        rows.append(("Extra Kconfig", ek_val))
    if manifest.get("custom_patches"):
        rows.append(("Custom Patches", ", ".join(f"`{p}`" for p in manifest["custom_patches"])))
    k_audit = manifest.get("kernel_audit") if isinstance(manifest.get("kernel_audit"), dict) else {}
    if k_audit.get("summary"):
        rows.append(("Kernel Audit", str(k_audit["summary"])))
    b_stats = manifest.get("build_stats") if isinstance(manifest.get("build_stats"), dict) else {}
    if b_stats.get("summary"):
        rows.append(("Build Stats", str(b_stats["summary"])))
    rows.append(("ZIP & SHA-256", f"`{zip_size}` · `{zip_sha}`"))
    boot_name = str(manifest.get("boot_img_name", "")).strip()
    if boot_name:
        boot_size = _fmt_mib(int(manifest.get("boot_img_size_bytes", 0)))
        boot_sha = str(manifest.get("boot_img_sha256", "n/a"))
        rows.append(("Fastboot `boot.img`", f"`{boot_name}` (`{boot_size}`, GKI v4) · `{boot_sha}`"))

    lines = [f"### `{zip_name}`", "", "| Field | Value |", "| --- | --- |"]
    for field, val in rows:
        lines.append(f"| **{field}** | {_md_escape(val)} |")
    if boot_name:
        lines.extend(
            [
                "",
                "> **Fastboot `boot.img` note:** Built as an AOSP GKI v4 header-only boot image (no ramdisk; suitable for GKI 2.0 devices such as `marble`). For daily flashing across different ROMs, the AnyKernel3 ZIP above is still recommended.",
            ]
        )
    changelog_lines = _render_changelog_lines(manifest.get("kernel_changelog"))
    if changelog_lines:
        lines.append("")
        lines.extend(changelog_lines)
    else:
        lines.append("")
    return lines


def generate_release_notes(
    artifacts_dir: Path,
    *,
    managers_json: Path = DEFAULT_MANAGERS_JSON,
    run_number: str = "",
    run_url: str = "",
    ota_url: str = "",
    fingerprint: str = "",
    diff_markdown: str = "",
    repository: str = "",
    restore_zip: Path | None = None,
) -> str:
    managers_cfg = json.loads(managers_json.read_text(encoding="utf-8")) if managers_json.is_file() else {}
    std_manifests = sorted(artifacts_dir.rglob("build-manifest.json"))
    pzqqt_manifests = sorted(artifacts_dir.rglob("pzqqt-manifest.json"))

    lines = ["## Automated Kernel Build Release", ""]
    if run_number and run_url:
        lines.append(f"Built from workflow run [#{run_number}]({run_url}). Pick the ZIP that matches your ROM.")
        lines.append("")
    elif run_number:
        lines.append(f"Built from workflow run #{run_number}. Pick the ZIP that matches your ROM.")
        lines.append("")

    rendered_any = False
    for path in std_manifests:
        data = json.loads(path.read_text(encoding="utf-8"))
        lines.extend(_render_standard_section(data, managers_cfg))
        rendered_any = True

    for path in pzqqt_manifests:
        data = json.loads(path.read_text(encoding="utf-8"))
        lines.extend(_render_pzqqt_section(data, managers_cfg))
        rendered_any = True

    if not rendered_any:
        zips = sorted(artifacts_dir.rglob("*.zip"))
        lines.append("### Artifacts")
        lines.append("")
        for zp in zips:
            sha_file = zp.with_name(zp.name + ".sha256")
            sha = sha_file.read_text(encoding="utf-8").split()[0] if sha_file.is_file() else "n/a"
            lines.append(f"- `{zp.name}` (`{_fmt_mib(zp.stat().st_size)}`) — SHA-256: `{sha}`")
        lines.append("")

    if diff_markdown.strip():
        lines.append(diff_markdown.strip())
        lines.append("")

    if ota_url:
        lines.extend(
            [
                "### In-App Kernel Flasher OTA",
                "",
                f"Paste this manifest URL in **Franco Kernel Manager**, **SmartPack-Kernel Manager**, or **Horizon Kernel Flasher**: `{ota_url}`",
                "",
            ]
        )

    if restore_zip is not None and restore_zip.is_file():
        r_sha_file = restore_zip.with_name(restore_zip.name + ".sha256")
        r_sha = r_sha_file.read_text(encoding="utf-8").split()[0] if r_sha_file.is_file() else ""
        r_meta = f"`{restore_zip.name}` (`{_fmt_mib(restore_zip.stat().st_size)}`)"
        if r_sha:
            r_meta += f" · SHA-256: `{r_sha}`"
        lines.extend(
            [
                "### Recovery / Restore Backup",
                "",
                f"Flash {r_meta} in Recovery or a kernel flasher to restore your backed-up boot image from `/sdcard/<device>-kernel-backup/` for the active slot (no PC/fastboot required) and clean up builder `service.d` scripts.",
                "",
            ]
        )

    verify_line = "Verify downloads with `sha256sum -c <filename>.zip.sha256` before flashing."
    if repository and "/" in repository:
        verify_line = (
            f"Verify downloads with `sha256sum -c <filename>.zip.sha256` or SLSA provenance via "
            f"`gh attestation verify <filename>.zip -R {repository}` before flashing."
        )
    lines.extend(["---", verify_line, ""])
    if fingerprint:
        lines.append(f"<!-- autobuild-fingerprint:{fingerprint} -->")
        lines.append("")

    audit_snap = collect_audit_snapshot(artifacts_dir)
    if audit_snap.get("entries"):
        lines.append(encode_marker("release-audit", audit_snap))
        lines.append("")
    repro_snap = collect_reproduce_snapshot(artifacts_dir)
    if repro_snap.get("items"):
        lines.append(encode_marker("release-reproduce", repro_snap))
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts-dir", type=Path, required=True, help="Directory holding downloaded workflow artifacts")
    parser.add_argument("--output", type=Path, required=True, help="Destination Markdown file for gh release --notes-file")
    parser.add_argument("--managers-json", type=Path, default=DEFAULT_MANAGERS_JSON, help="Path to config/managers.json")
    parser.add_argument("--run-number", default="", help="GitHub Actions run number")
    parser.add_argument("--run-url", default="", help="GitHub Actions run URL")
    parser.add_argument("--ota-url", default="", help="Optional URL to the release ota.json asset")
    parser.add_argument("--fingerprint", default="", help="Optional auto-build upstream fingerprint marker")
    parser.add_argument("--diff-file", type=Path, default=None, help="Optional Markdown file with diff vs previous release")
    parser.add_argument("--repository", default="", help="Optional GitHub repository (owner/repo) for SLSA verify command")
    parser.add_argument("--title-out", type=Path, default=None, help="Optional destination file for auto-generated release title")
    parser.add_argument("--fallback-title", default="", help="Fallback release title if no manifests are found")
    parser.add_argument("--restore-zip", type=Path, default=None, help="Optional restore-boot-<device>.zip path to document in notes")
    args = parser.parse_args(argv)

    diff_md = ""
    if args.diff_file is not None and args.diff_file.is_file():
        diff_md = args.diff_file.read_text(encoding="utf-8")

    notes = generate_release_notes(
        args.artifacts_dir,
        managers_json=args.managers_json,
        run_number=args.run_number,
        run_url=args.run_url,
        ota_url=args.ota_url,
        fingerprint=args.fingerprint,
        diff_markdown=diff_md,
        repository=args.repository,
        restore_zip=args.restore_zip,
    )
    args.output.write_text(notes, encoding="utf-8")
    if args.title_out is not None:
        title = generate_release_title(args.artifacts_dir, fallback=args.fallback_title)
        args.title_out.parent.mkdir(parents=True, exist_ok=True)
        args.title_out.write_text(f"{title}\n" if title else "", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
