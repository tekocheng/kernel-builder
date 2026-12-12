#!/usr/bin/env python3
"""Write machine-readable provenance files and structured GitHub Step Summaries."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import urllib.parse
from collections.abc import Mapping
from pathlib import Path
from typing import Any


def read_text(directory: Path, name: str, default: str = "") -> str:
    path = directory / name
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return default


def read_json_file(directory: Path, name: str) -> dict[str, object]:
    path = directory / name
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def format_size_mib(size_bytes: int) -> str:
    return f"{size_bytes / (1024 * 1024):.2f} MiB"


def shorten_commit_spec(raw: str) -> str:
    text = raw.strip()
    if not text or text == "unknown":
        return text or "n/a"
    if "," in text or "=" in text:
        parts: list[str] = []
        for item in text.split(","):
            item = item.strip()
            if not item:
                continue
            if "=" in item:
                key, _, val = item.partition("=")
                val = val.strip()
                if re.fullmatch(r"[0-9a-fA-F]{12,40}", val):
                    val = val[:12]
                parts.append(f"{key.strip()}={val}")
            else:
                parts.append(item[:12] if re.fullmatch(r"[0-9a-fA-F]{12,40}", item) else item)
        return ", ".join(parts)
    if re.fullmatch(r"[0-9a-fA-F]{12,40}", text):
        return text[:12]
    return text


def parse_susfs_version(raw: str) -> str:
    match = re.search(r'"([^"]+)"', raw)
    return match.group(1) if match else raw.strip()


def md_escape(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ").strip()


def project_commits(directory: Path) -> list[dict[str, str]]:
    path = directory / "project-commits.tsv"
    records: list[dict[str, str]] = []
    if not path.is_file():
        return records
    for line in path.read_text(encoding="utf-8").splitlines():
        columns = line.split("\t")
        if len(columns) != 4:
            continue
        project_path, url, revision, commit = columns
        records.append({"path": project_path, "url": url, "requested_revision": revision, "commit": commit})
    return records


def format_reproduce_markdown(workflow_file: str, inputs: dict[str, str], notes: list[str] | None = None) -> tuple[dict[str, object], str]:
    clean_inputs = {k: v for k, v in inputs.items() if v != ""}
    cmd_parts = ["gh", "workflow", "run", workflow_file]
    for key, val in clean_inputs.items():
        cmd_parts.extend(["-f", f"{key}={val}"])
    gh_cli = " \\\n  ".join(
        [
            " ".join(cmd_parts[:4]),
            *[f"-f {shlex.quote(f'{k}={v}')}" for k, v in clean_inputs.items()],
        ]
    )
    payload: dict[str, object] = {
        "workflow": workflow_file,
        "inputs": clean_inputs,
        "gh_cli": " ".join(shlex.quote(p) for p in cmd_parts),
    }
    if notes:
        payload["notes"] = notes

    md_lines = [
        "```bash",
        gh_cli,
        "```",
        "",
        "```json",
        json.dumps(clean_inputs, indent=2),
        "```",
    ]
    if notes:
        md_lines.extend(["", *[f"- {item}" for item in notes]])
    return payload, "\n".join(md_lines)


def read_changelog(directory: Path, limit: int = 8) -> list[str]:
    raw = read_text(directory, "kernel-changelog.txt", "")
    if not raw:
        return []
    entries: list[str] = []
    for line in raw.splitlines():
        cleaned = " ".join(line.strip().split())
        if cleaned:
            entries.append(cleaned)
        if len(entries) >= limit:
            break
    return entries


def format_changelog_bullets(commits: list[str]) -> list[str]:
    bullets: list[str] = []
    for entry in commits:
        sha, sep, subject = entry.partition(" ")
        if sep and re.fullmatch(r"[0-9a-fA-F]{7,40}", sha):
            bullets.append(f"- `{sha}` {subject}")
        else:
            bullets.append(f"- {entry}")
    return bullets


def render_table_summary(
    title: str,
    rows: list[tuple[str, str]],
    *,
    subtitle: str = "",
    proc_version: str = "",
    build_info: str = "",
    reproduce_md: str = "",
    changelog: list[str] | None = None,
) -> str:
    lines = [f"### {title}", ""]
    if subtitle:
        lines.extend([subtitle, ""])
    lines.extend(["| Field | Value |", "| --- | --- |"])
    for field, value in rows:
        lines.append(f"| **{field}** | {md_escape(value)} |")
    if changelog:
        lines.extend(["", "<details>", f"<summary>Recent kernel commits ({len(changelog)})</summary>", ""])
        lines.extend(format_changelog_bullets(changelog))
        lines.append("</details>")
    if proc_version or build_info:
        lines.extend(["", "<details>", "<summary>Kernel version &amp; full provenance</summary>", ""])
        if proc_version:
            lines.extend(["```text", proc_version, "```", ""])
        if build_info:
            lines.extend(["```text", build_info, "```", ""])
        lines.append("</details>")
    if reproduce_md:
        lines.extend(["", "<details>", "<summary>Reproduce this exact build (pinned refs)</summary>", "", reproduce_md, "", "</details>"])
    lines.append("")
    return "\n".join(lines)


def write_pzqqt_summary(release: Path, zip_name: str, summary_path: Path | None) -> None:
    zip_path = release / zip_name
    if not zip_path.is_file():
        raise SystemExit(f"ZIP output not found: {zip_path}")

    env = os.environ
    zip_sum = sha256(zip_path)
    zip_size = format_size_mib(zip_path.stat().st_size)

    variant_label = env.get("VARIANT_LABEL", "Pzqqt")
    kernel_ref = env.get("KERNEL_REF", "")
    short_sha = env.get("SHORT_SHA", "")
    ak3_repo = env.get("AK3_REPO", "")
    ak3_ref = env.get("AK3_REF", "")
    custom_uname = env.get("CUSTOM_LOCALVERSION", "") or "default"
    ksu_repo = env.get("KSU_REPO", "tiann/KernelSU")
    ksu_ref = env.get("KSU_REF", "main")
    susfs_channel = env.get("SUSFS_CHANNEL", "")
    susfs_branch = env.get("SUSFS_BRANCH", "gki-android12-5.10")
    susfs_included = env.get("SUSFS_INCLUDED", "false") == "true"

    uname_release = read_text(release, "kernel-release.txt", "n/a")
    proc_version = read_text(release, "proc-version.txt", "")
    kernel_full_sha = read_text(release, "kernel-commit.txt", "") or short_sha
    ak3_full_sha = read_text(release, "anykernel-commit.txt", "")
    toolchain_name = env.get("TOOLCHAIN", "llvm-slim-23.1.7") or "llvm-slim-23.1.7"
    toolchain_ver = read_text(release, "toolchain-version.txt", "")
    ksu_raw_commit = read_text(release, "manager-commit.txt", "")
    ksu_commit = shorten_commit_spec(ksu_raw_commit)
    ksu_version = read_text(release, "manager-version.txt", "")
    ksu_susfs_commit = shorten_commit_spec(read_text(release, "manager-susfs-commit.txt", ""))
    ksu_susfs_version = read_text(release, "manager-susfs-version.txt", "")
    susfs_raw_commit = read_text(release, "susfs-commit.txt", "")
    susfs_commit = shorten_commit_spec(susfs_raw_commit)
    susfs_version = parse_susfs_version(read_text(release, "susfs-version.txt", ""))

    ksu_meta = f"`{ksu_commit}`" + (f" · ver `{ksu_version}`" if ksu_version else "")
    ksu_cell = f"`{ksu_repo}@{ksu_ref}` ({ksu_meta})"
    if susfs_included and ((ksu_susfs_commit and ksu_susfs_commit != "n/a") or ksu_susfs_version):
        pin_parts = []
        if ksu_susfs_commit and ksu_susfs_commit != "n/a":
            pin_parts.append(f"`{ksu_susfs_commit}`")
        if ksu_susfs_version:
            pin_parts.append(f"ver `{ksu_susfs_version}`")
        ksu_cell += f" · +SUSFS pinned: {' · '.join(pin_parts)}"

    if susfs_included:
        susfs_bits = [f"`{susfs_channel or 'enabled'}`", f"`{susfs_branch}`"]
        if susfs_version:
            susfs_bits.append(f"`{susfs_version}`")
        if susfs_commit and susfs_commit != "n/a":
            susfs_bits.append(f"(`{susfs_commit}`)")
        susfs_cell = " · ".join(susfs_bits)
    else:
        susfs_cell = "disabled"

    tc_cell = f"`{toolchain_name}`"
    if toolchain_ver:
        tc_cell += f" ({toolchain_ver.splitlines()[0][:64]})"

    rows = [
        ("Variant", f"`{variant_label}` ({'HyperOS' if variant_label.lower() == 'melt' else 'AOSP'})"),
        ("Kernel Source", f"`Pzqqt/android_kernel_xiaomi_marble@{kernel_ref}` (`{short_sha or 'n/a'}`)"),
        ("Kernel `uname`", f"`{uname_release}` (custom: `{custom_uname}`)"),
        ("Toolchain", tc_cell),
        ("Root Manager", ksu_cell),
        ("SUSFS", susfs_cell),
        (
            "AnyKernel3",
            f"`{ak3_repo}@{ak3_ref}`"
            + (" (full modules + DTB)" if variant_label.lower() == "melt" else ""),
        ),
        ("Output ZIP", f"`{zip_size}` · SHA-256 `{zip_sum}`"),
    ]
    extra_kconfig_status = read_text(release, "extra-kconfig-status.txt", "")
    custom_patches = [line for line in read_text(release, "custom-patches.txt", "").splitlines() if line]
    autofix_report = [line.strip() for line in read_text(release, "autofix-report.txt", "").splitlines() if line.strip()]
    kernel_changelog = read_changelog(release)
    build_stats = read_json_file(release, "build-stats.json")
    kernel_audit = read_json_file(release, "kernel-audit.json")

    if env.get("EXTRA_KCONFIG"):
        ek_val = f"`{env['EXTRA_KCONFIG']}`"
        if extra_kconfig_status:
            ek_val += f" ({extra_kconfig_status})"
        rows.insert(-1, ("Extra Kconfig", ek_val))
    if custom_patches:
        rows.insert(-1, ("Custom Patches", ", ".join(f"`{p}`" for p in custom_patches)))
    if autofix_report:
        rows.insert(-1, ("Auto-Fixes", "; ".join(autofix_report[:4])))
    if kernel_audit.get("summary"):
        rows.insert(-1, ("Kernel Audit", str(kernel_audit["summary"])))
    if build_stats.get("summary"):
        rows.insert(-1, ("Build Stats", str(build_stats["summary"])))
    boot_imgs = sorted(release.glob("*.img"))
    boot_img_path = boot_imgs[0] if boot_imgs else None
    boot_img_sum = sha256(boot_img_path) if boot_img_path else ""
    if boot_img_path is not None:
        rows.append(
            (
                "Fastboot `boot.img`",
                f"`{boot_img_path.name}` (`{format_size_mib(boot_img_path.stat().st_size)}`, GKI v4) · SHA-256 `{boot_img_sum}`",
            )
        )
    repro_inputs = {
        "variant": variant_label.lower(),
        "kernel_ref": kernel_full_sha or kernel_ref,
        "ak3_ref": ak3_full_sha or ak3_ref,
        "toolchain": toolchain_name,
        "ksu_repo": ksu_repo,
        "ksu_ref": ksu_raw_commit if re.fullmatch(r"[0-9a-fA-F]{12,40}", ksu_raw_commit) else ksu_ref,
        "susfs": (susfs_channel or "latest") if susfs_included else "none",
        "susfs_ref": susfs_raw_commit if (susfs_included and re.fullmatch(r"[0-9a-fA-F]{12,40}", susfs_raw_commit)) else "",
        "kernel_name": env.get("CUSTOM_LOCALVERSION", "").lstrip("-"),
        "uname_hash": "false" if env.get("USE_UNAME_HASH", "true").strip().lower() == "false" else "",
        "extra_kconfig": env.get("EXTRA_KCONFIG", ""),
        "build_boot_img": "true" if boot_img_path is not None or env.get("BUILD_BOOT_IMG") == "true" else "",
        "post_boot_tweaks": "true" if env.get("ENABLE_POST_BOOT_TWEAKS") == "true" else "",
    }
    reproduce_payload, reproduce_md = format_reproduce_markdown("build-pzqqt.yml", repro_inputs)
    (release / "reproduce.json").write_text(
        json.dumps(reproduce_payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    pzqqt_manifest = {
        "schema_version": 1,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "variant_label": variant_label,
        "rom": "HyperOS" if variant_label.lower() == "melt" else "AOSP",
        "kernel_repository": "Pzqqt/android_kernel_xiaomi_marble",
        "kernel_ref": kernel_ref,
        "kernel_commit": kernel_full_sha,
        "short_sha": short_sha,
        "kernel_release": uname_release,
        "custom_localversion": custom_uname,
        "toolchain": toolchain_name,
        "toolchain_version": toolchain_ver,
        "ksu_repo": ksu_repo,
        "ksu_ref": ksu_ref,
        "ksu_commit": ksu_commit,
        "ksu_version": ksu_version,
        "ksu_susfs_commit": ksu_susfs_commit if susfs_included else "",
        "ksu_susfs_version": ksu_susfs_version if susfs_included else "",
        "susfs_included": susfs_included,
        "susfs_channel": susfs_channel,
        "susfs_branch": susfs_branch,
        "susfs_version": susfs_version,
        "susfs_commit": susfs_commit if susfs_included else "",
        "ak3_repo": ak3_repo,
        "ak3_ref": ak3_ref,
        "ak3_commit": ak3_full_sha,
        "melt_ak3_mode": env.get("MELT_AK3_MODE", ""),
        "extra_kconfig": env.get("EXTRA_KCONFIG", ""),
        "extra_kconfig_status": extra_kconfig_status,
        "custom_patches": custom_patches,
        "autofix_report": autofix_report,
        "kernel_changelog": kernel_changelog,
        "kernel_audit": kernel_audit,
        "build_stats": build_stats,
        "reproduce": reproduce_payload,
        "zip_name": zip_name,
        "zip_size_bytes": zip_path.stat().st_size,
        "zip_sha256": zip_sum,
        "boot_img_name": boot_img_path.name if boot_img_path is not None else "",
        "boot_img_size_bytes": boot_img_path.stat().st_size if boot_img_path is not None else 0,
        "boot_img_sha256": boot_img_sum,
    }
    (release / "pzqqt-manifest.json").write_text(
        json.dumps(pzqqt_manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    if summary_path is not None:
        markdown = render_table_summary(
            zip_name,
            rows,
            proc_version=proc_version,
            reproduce_md=reproduce_md,
            changelog=kernel_changelog,
        )
        with summary_path.open("a", encoding="utf-8") as fh:
            fh.write(markdown)


def _sanitize_toolchain_url(url: str) -> str:
    if not url:
        return ""
    parsed = urllib.parse.urlsplit(url)
    safe_netloc = parsed.hostname or ""
    if parsed.port:
        safe_netloc += f":{parsed.port}"
    return urllib.parse.urlunsplit((parsed.scheme, safe_netloc, parsed.path, "", ""))


def collect_build_context(release: Path, env: Mapping[str, str], menu_variants: str) -> dict[str, Any]:
    """Collect device, source, manager, feature, toolchain, build, and workflow metadata."""
    device = {
        "key": env.get("DEVICE", ""),
        "architecture": env.get("ARCH", ""),
        "name1": env.get("DEVICE_NAME_1", ""),
        "name2": env.get("DEVICE_NAME_2", ""),
    }
    source = {
        "key": env.get("SOURCE_KEY", ""),
        "display": env.get("SOURCE_DISPLAY", ""),
        "rom": env.get("ROM_LABEL", ""),
        "fetch_method": env.get("FETCH", ""),
        "repository": env.get("KERNEL_REPO", ""),
        "requested_revision": env.get("KERNEL_REF", ""),
        "manifest_repository": env.get("MANIFEST_REPO", ""),
        "manifest_revision": env.get("MANIFEST_REF", ""),
        "kernel_revision_override": env.get("SOURCE_REF_OVERRIDE", ""),
        "manifest_commit": read_text(release, "manifest-commit.txt", ""),
        "kernel_path": env.get("KERNEL_PATH", ""),
        "commit": read_text(release, "kernel-commit.txt", "unknown"),
        "changelog": read_changelog(release),
        "manifest_projects": project_commits(release),
    }
    manager = {
        "key": env.get("MANAGER", ""),
        "display": env.get("MANAGER_DISPLAY", ""),
        "repository": env.get("MANAGER_REPO", ""),
        "requested_revision": env.get("MANAGER_REF", ""),
        "commit": read_text(release, "manager-commit.txt", "unknown"),
        "version": read_text(release, "manager-version.txt", ""),
        "setup_script_sha256": read_text(release, "manager-setup.sha256", ""),
    }
    droidspaces_ver = read_text(release, "droidspaces-version.txt", "")
    features = {
        "susfs": env.get("ENABLE_SUSFS", "false") == "true" or bool(read_text(release, "susfs-commit.txt", "")),
        "susfs_repository": env.get("SUSFS_REPO", ""),
        "susfs_branch": env.get("SUSFS_BRANCH", ""),
        "susfs_requested_revision": env.get("SUSFS_REF", "") or "branch tip",
        "susfs_ksu_ref": env.get("SUSFS_KSU_REF", ""),
        "susfs_commit": read_text(release, "susfs-commit.txt", ""),
        "susfs_version": read_text(release, "susfs-version.txt", ""),
        "nomount": env.get("ENABLE_NOMOUNT", "false") == "true",
        "nomount_repository": env.get("NOMOUNT_REPO", ""),
        "nomount_revision": env.get("NOMOUNT_REF", ""),
        "nomount_setup_sha256": read_text(release, "nomount-setup.sha256", ""),
        "droidspaces": bool(droidspaces_ver) or env.get("ENABLE_DROIDSPACES", "false") == "true",
        "droidspaces_version": droidspaces_ver,
    }
    compiler = {
        "name": env.get("TOOLCHAIN", ""),
        "url": _sanitize_toolchain_url(env.get("TOOLCHAIN_URL", "")),
        "expected_sha256": env.get("TOOLCHAIN_SHA256", ""),
        "archive_sha256": read_text(release, "toolchain-archive.sha256", ""),
        "git": env.get("TOOLCHAIN_GIT", ""),
        "git_branch": env.get("TOOLCHAIN_GIT_BRANCH", ""),
        "git_dir": env.get("TOOLCHAIN_GIT_DIR", ""),
        "git_commit": read_text(release, "toolchain-commit.txt", ""),
        "version": read_text(release, "toolchain-version.txt", ""),
    }
    build = {
        "lto": env.get("LTO", ""),
        "scope": env.get("BUILD_SCOPE", ""),
        "defconfig_mode": env.get("DEFCONFIG_MODE", ""),
        "single_defconfig": env.get("DEFCONFIG_SINGLE", ""),
        "gki_fragments": env.get("GKI_FRAGMENTS", "").split(),
        "ccache": env.get("USE_CCACHE", "false") == "true",
        "build_user": env.get("KBUILD_BUILD_USER", ""),
        "build_host": env.get("KBUILD_BUILD_HOST", ""),
        "kernel_release": read_text(release, "kernel-release.txt", ""),
        "menu_variants": menu_variants,
        "extra_kconfig": env.get("EXTRA_KCONFIG", ""),
        "extra_kconfig_status": read_text(release, "extra-kconfig-status.txt", ""),
        "custom_patches": [line for line in read_text(release, "custom-patches.txt", "").splitlines() if line],
        "autofix_report": [line.strip() for line in read_text(release, "autofix-report.txt", "").splitlines() if line.strip()],
        "audit": read_json_file(release, "kernel-audit.json"),
        "stats": read_json_file(release, "build-stats.json"),
        "kmi": read_json_file(release, "kmi-check.json"),
        "anykernel_commit": read_text(release, "anykernel-commit.txt", ""),
        "skipped_techpack": [line for line in read_text(release, "skipped-techpack.txt", "").splitlines() if line],
    }
    workflow = {
        "repository": env.get("GITHUB_REPOSITORY", ""),
        "run_id": env.get("GITHUB_RUN_ID", ""),
        "run_number": env.get("GITHUB_RUN_NUMBER", ""),
        "commit": env.get("GITHUB_SHA", ""),
        "ref": env.get("GITHUB_REF", ""),
    }
    return {
        "workflow": workflow,
        "device": device,
        "source": source,
        "manager": manager,
        "features": features,
        "compiler": compiler,
        "build": build,
    }


def _resolve_nomount_repro_choice(nomount_revision: str, env: Mapping[str, str]) -> str:
    nomount_choice_env = (env.get("NOMOUNT_CHOICE") or "").strip().lower()
    if nomount_choice_env in {"dev", "stable"}:
        return nomount_choice_env
    patch_cfg_path = Path(__file__).resolve().parents[1] / "config" / "patch.json"
    if patch_cfg_path.is_file():
        try:
            nm_channels = json.loads(patch_cfg_path.read_text(encoding="utf-8")).get("nomount", {}).get("channels", {})
            for ch_name, ch_val in nm_channels.items():
                if isinstance(ch_val, dict) and str(ch_val.get("ref", "")) == str(nomount_revision):
                    return ch_name
        except (OSError, json.JSONDecodeError):
            pass
    return "dev"


def build_reproduce_spec(
    ctx: dict[str, Any],
    env: Mapping[str, str],
    menu_variants: str,
) -> tuple[dict[str, object], str]:
    """Build the reproduce.json payload and its Markdown details block."""
    device, source, manager = ctx["device"], ctx["source"], ctx["manager"]
    features, compiler, build = ctx["features"], ctx["compiler"], ctx["build"]

    mgr_keys = [m.strip() for m in manager["key"].split(",") if m.strip() and m.strip() != "none"]
    mgr_cfg_path = Path(__file__).resolve().parents[1] / "config" / "managers.json"
    if mgr_cfg_path.is_file():
        mgr_data = json.loads(mgr_cfg_path.read_text(encoding="utf-8"))
        mgr_checkbox_map = {k: f"build_{k.replace('-', '_')}" for k in mgr_data if k != "none"}
    else:
        mgr_checkbox_map = {
            "kernelsu": "build_kernelsu",
            "kernelsu-next": "build_kernelsu_next",
            "sukisu-nova": "build_sukisu_nova",
            "bakasu": "build_bakasu",
        }
    is_custom_source = source["key"] == "custom"
    is_aospa_wf = (
        source["key"] == "aospa-shadedark"
        or env.get("WORKFLOW_FILE") == "build-aospa.yml"
        or env.get("GITHUB_WORKFLOW") == "Build Kernel AOSPA"
    ) and not is_custom_source
    if is_custom_source:
        target_wf = "build-custom.yml"
    elif is_aospa_wf:
        target_wf = "build-aospa.yml"
    else:
        target_wf = "build-aosp.yml"

    wf_path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / target_wf
    declared_wf_inputs: set[str] | None = None
    if wf_path.is_file():
        wf_text = wf_path.read_text(encoding="utf-8", errors="replace")
        m_disp = re.search(r"(?ms)^  workflow_dispatch:\n    inputs:\n(.*?)(?=^ {0,4}\S|\Z)", wf_text)
        if m_disp:
            declared_wf_inputs = set(re.findall(r"(?m)^      ([A-Za-z_][A-Za-z0-9_]*):\s*$", m_disp.group(1)))

    pinned_kernel_sha = source["commit"] if re.fullmatch(r"[0-9a-fA-F]{12,40}", source["commit"]) else ""
    repro_inputs: dict[str, str] = {"device": device["key"]}
    if is_custom_source:
        repro_inputs["custom_type"] = source["fetch_method"] or "manifest"
        if source["fetch_method"] == "manifest":
            cs_repo = source["manifest_repository"]
            cs_ref = source["manifest_revision"]
            repro_inputs["custom_source"] = f"{cs_repo}#{cs_ref}" if cs_repo and cs_ref and "#" not in cs_repo else cs_repo
        else:
            cs_repo = source["repository"]
            cs_ref = source["requested_revision"]
            repro_inputs["custom_source"] = (
                f"{cs_repo}#{cs_ref}" if cs_repo and cs_ref and cs_ref != "HEAD" and "#" not in cs_repo else cs_repo
            )
        repro_inputs["custom_path"] = source["kernel_path"] if source["fetch_method"] == "manifest" else ""
    elif not is_aospa_wf:
        repro_inputs["kernel_source"] = source["key"]
    if pinned_kernel_sha:
        repro_inputs["source_ref"] = pinned_kernel_sha
    for mk, cb_name in mgr_checkbox_map.items():
        if declared_wf_inputs is not None and cb_name not in declared_wf_inputs:
            continue
        repro_inputs[cb_name] = "true" if mk in mgr_keys else "false"
    if len(mgr_keys) == 1 and re.fullmatch(r"[0-9a-fA-F]{12,40}", manager["commit"]):
        repro_inputs["manager_ref"] = manager["commit"]

    susfs_choice_env = env.get("SUSFS_CHOICE", "")
    if features["susfs"]:
        repro_inputs["susfs"] = susfs_choice_env if susfs_choice_env and susfs_choice_env not in {"none", "false"} else "latest"
    else:
        repro_inputs["susfs"] = "none"
    repro_inputs["nomount"] = (
        _resolve_nomount_repro_choice(features["nomount_revision"], env) if features["nomount"] else "none"
    )
    repro_inputs["droidspaces"] = "true" if features["droidspaces"] else "false"
    repro_inputs["toolchain"] = compiler["name"]
    repro_inputs["lto"] = build["lto"]
    repro_inputs["build_scope"] = "image-menu" if menu_variants else build["scope"]
    if is_custom_source and env.get("USE_UNAME_STYLE") == "aospa":
        repro_inputs["uname_style"] = "aospa"
    if not is_aospa_wf:
        run_id_val = (env.get("USE_UNAME_RUN_ID") or "").strip()
        if run_id_val and run_id_val.lower() != "auto":
            repro_inputs["uname_run_id"] = run_id_val
    if env.get("KERNEL_NAME"):
        repro_inputs["kernel_name"] = env["KERNEL_NAME"]
    uname_hash_raw = env.get("UNAME_HASH")
    if uname_hash_raw is None or not uname_hash_raw.strip():
        uname_hash_raw = env.get("USE_UNAME_HASH", "true")
    if uname_hash_raw.strip().lower() == "false":
        repro_inputs["uname_hash"] = "false"
    if build["extra_kconfig"]:
        repro_inputs["extra_kconfig"] = build["extra_kconfig"]
    if env.get("BUILD_BOOT_IMG") == "true":
        repro_inputs["build_boot_img"] = "true"
    if env.get("ENABLE_POST_BOOT_TWEAKS") == "true":
        repro_inputs["post_boot_tweaks"] = "true"

    repro_notes: list[str] = []
    if source["fetch_method"] == "manifest" and source["manifest_commit"]:
        repro_notes.append(f"Manifest commit at build time: `{source['manifest_commit']}`")
    if features["susfs"] and re.fullmatch(r"[0-9a-fA-F]{12,40}", features["susfs_commit"]):
        repro_notes.append(f"SUSFS commit at build time: `{features['susfs_commit']}`")
    if features["nomount"] and features["nomount_revision"]:
        repro_notes.append(f"NoMount ref at build time: `{features['nomount_revision']}`")
    if len(mgr_keys) > 1 and manager["commit"] and manager["commit"] != "unknown":
        repro_notes.append(f"Menu manager commits: `{manager['commit']}`")
    return format_reproduce_markdown(target_wf, repro_inputs, notes=repro_notes or None)


def collect_release_artifacts(release: Path) -> list[dict[str, object]]:
    """Hash all distributable and provenance files under release/."""
    artifacts: list[dict[str, object]] = []
    for path in sorted(release.iterdir()):
        if not path.is_file() or path.name in {"build-manifest.json", "build-info.txt"}:
            continue
        if path.suffix in {".zip", ".img", ".gz", ".dtb", ".txt", ".sha256", ".tsv", ".json"} or path.name in {
            "Image",
            "Image.gz",
            "Image.gz-dtb",
        }:
            artifacts.append({"name": path.name, "size_bytes": path.stat().st_size, "sha256": sha256(path)})
    return artifacts


def format_build_info(ctx: dict[str, Any], env: Mapping[str, str], zip_name: str, zip_sum: str) -> str:
    """Render the plain-text build-info.txt provenance report."""
    device, source, manager = ctx["device"], ctx["source"], ctx["manager"]
    features, compiler, build = ctx["features"], ctx["compiler"], ctx["build"]
    kernel_repository = source["repository"] or source["manifest_repository"]
    kernel_revision = source["requested_revision"] or source["manifest_revision"]
    if source["kernel_revision_override"] and source["fetch_method"] == "manifest":
        kernel_revision += f" (kernel project override: {source['kernel_revision_override']})"
    lines = [
        f"device: {device['key']} ({device['name1']} {device['name2']})",
        f"architecture: {device['architecture']}",
        f"kernel_name: {env.get('KERNEL_NAME', '') or 'default'} ({build['build_user']}@{build['build_host']})",
        f"source: {source['display']} [{source['key']}] {source['rom']}",
        f"fetch: {source['fetch_method']}",
        f"kernel/manifest: {kernel_repository} @ {kernel_revision}",
        f"kernel_commit: {source['commit']}",
        f"manager: {manager['display']} {manager['repository']}@{manager['requested_revision']}",
        f"manager_commit: {manager['commit']}",
        f"manager_version: {manager['version'] or 'n/a'}",
        f"manager_setup_sha256: {manager['setup_script_sha256'] or 'n/a'}",
        f"susfs: {features['susfs']} {features['susfs_branch']} {features['susfs_requested_revision']} {features['susfs_version']}",
        f"susfs_commit: {features['susfs_commit'] or 'n/a'}",
        f"nomount: {features['nomount']} {features['nomount_revision']}",
        f"nomount_setup_sha256: {features['nomount_setup_sha256'] or 'n/a'}",
        f"droidspaces: {features['droidspaces']} {features['droidspaces_version'] or 'n/a'}",
        f"toolchain: {compiler['name']}",
        f"manifest_commit: {source['manifest_commit'] or 'n/a'}",
        f"anykernel_commit: {build['anykernel_commit'] or 'n/a'}",
        (
            f"toolchain_git_commit: {compiler['git_commit'] or 'not recorded'}"
            if compiler["git"]
            else f"toolchain_archive_sha256: {compiler['archive_sha256'] or 'not recorded'}"
        ),
        f"lto: {build['lto']}",
        f"scope: {build['scope']}",
        f"skipped_techpack_count: {len(build['skipped_techpack'])}",
        f"zip: {zip_name}",
        f"zip_sha256: {zip_sum}",
        "build_manifest: build-manifest.json",
        "project_commits: project-commits.tsv",
    ]
    return "\n".join(lines)


def write_standard_step_summary(
    release: Path,
    ctx: dict[str, Any],
    artifacts: list[dict[str, object]],
    zip_path: Path,
    zip_sum: str,
    build_info_text: str,
    repro_md: str,
    menu_variants: str,
    summary_path: Path,
) -> None:
    """Append the Markdown build summary table for standard kernel builds."""
    device, source, manager = ctx["device"], ctx["source"], ctx["manager"]
    features, compiler, build = ctx["features"], ctx["compiler"], ctx["build"]
    kernel_repository = source["repository"] or source["manifest_repository"]
    kernel_revision = source["requested_revision"] or source["manifest_revision"]
    if source["kernel_revision_override"] and source["fetch_method"] == "manifest":
        kernel_revision += f" (kernel project override: {source['kernel_revision_override']})"

    uname_release = read_text(release, "kernel-release.txt", "n/a")
    proc_version = read_text(release, "proc-version.txt", "")
    zip_size = format_size_mib(zip_path.stat().st_size)

    manager_commit_short = shorten_commit_spec(manager["commit"])
    if manager["key"] == "none":
        manager_cell = "None (stock)"
    else:
        mgr_ref = f" `{manager['repository']}@{manager['requested_revision']}`" if manager["repository"] else ""
        mgr_meta = f"`{manager_commit_short}`"
        if manager["version"]:
            mgr_meta += f" · ver `{manager['version']}`"
        manager_cell = f"{manager['display']}{mgr_ref} ({mgr_meta})"

    if features["susfs"]:
        susfs_ver = parse_susfs_version(features["susfs_version"])
        susfs_parts = [f"`{features['susfs_branch']}`"]
        if susfs_ver:
            susfs_parts.append(f"`{susfs_ver}`")
        if features["susfs_commit"]:
            susfs_parts.append(f"(`{shorten_commit_spec(features['susfs_commit'])}`)")
        susfs_cell = " · ".join(susfs_parts)
    else:
        susfs_cell = "disabled"

    extras: list[str] = []
    if features["nomount"]:
        extras.append(f"NoMount (`{features['nomount_revision']}`)")
    if features["droidspaces"]:
        extras.append(f"Droidspaces (`{features['droidspaces_version'] or 'enabled'}`)")
    if build["extra_kconfig"]:
        ek_label = f"Extra Kconfig (`{build['extra_kconfig']}`"
        if build["extra_kconfig_status"]:
            ek_label += f", {build['extra_kconfig_status']}"
        ek_label += ")"
        extras.append(ek_label)
    if build["custom_patches"]:
        extras.append(f"Patches ({', '.join(f'`{p}`' for p in build['custom_patches'])})")
    extras_cell = " · ".join(extras) if extras else "none"

    tc_cell = f"`{compiler['name']}`"
    if compiler["version"]:
        tc_cell += f" ({compiler['version'].splitlines()[0][:64]})"

    scope_label = "image-menu" if menu_variants else build["scope"]
    subtitle = f"Menu ZIP: stock `Image` plus {menu_variants}." if menu_variants else ""
    rows = [
        ("Device", f"`{device['key']}` (`{device['name1']}` / `{device['name2']}`) · `{device['architecture']}`"),
        ("Source", f"{source['display']} (`{kernel_repository}@{kernel_revision}`, `{shorten_commit_spec(source['commit'])}`)"),
        ("Kernel `uname`", f"`{uname_release}`"),
        ("Scope & LTO", f"`{scope_label}` · `lto={build['lto']}` · `ccache={'on' if build['ccache'] else 'off'}`"),
        ("Root Manager", manager_cell),
        ("SUSFS", susfs_cell),
        ("Extra Patches", extras_cell),
        ("Toolchain", tc_cell),
        ("Output ZIP", f"`{zip_size}` · SHA-256 `{zip_sum}`"),
    ]
    if build["audit"].get("summary"):
        rows.insert(-1, ("Kernel Audit", str(build["audit"]["summary"])))
    if build["stats"].get("summary"):
        rows.insert(-1, ("Build Stats", str(build["stats"]["summary"])))
    if build["kmi"].get("summary"):
        rows.insert(-1, ("KMI Check", str(build["kmi"]["summary"])))
    if build.get("autofix_report"):
        rows.insert(-1, ("Auto-Fixes", "; ".join(build["autofix_report"][:4])))
    boot_entry = next((a for a in artifacts if str(a.get("name", "")).endswith(".img")), None)
    if boot_entry is not None:
        rows.append(
            (
                "Fastboot `boot.img`",
                f"`{boot_entry['name']}` (`{format_size_mib(int(boot_entry['size_bytes']))}`, GKI v4) · SHA-256 `{boot_entry['sha256']}`",
            )
        )
    markdown = render_table_summary(
        zip_path.name,
        rows,
        subtitle=subtitle,
        proc_version=proc_version,
        build_info=build_info_text,
        reproduce_md=repro_md,
        changelog=source["changelog"],
    )
    with summary_path.open("a", encoding="utf-8") as fh:
        fh.write(markdown)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release-dir", required=True, type=Path)
    parser.add_argument("--zip-name", required=True)
    parser.add_argument("--step-summary", default="", help="Optional path to GITHUB_STEP_SUMMARY")
    parser.add_argument("--menu-variants", default="", help="Optional menu patch list for image-menu summaries")
    parser.add_argument("--pzqqt-summary", action="store_true", help="Render summary table for build-pzqqt.yml")
    args = parser.parse_args()

    release = args.release_dir.resolve()
    if args.pzqqt_summary:
        write_pzqqt_summary(
            release,
            args.zip_name,
            Path(args.step_summary) if args.step_summary else None,
        )
        return

    zip_path = release / args.zip_name
    if not zip_path.is_file():
        raise SystemExit(f"ZIP output not found: {zip_path}")

    env = os.environ
    ctx = collect_build_context(release, env, args.menu_variants)
    std_repro_payload, std_repro_md = build_reproduce_spec(ctx, env, args.menu_variants)
    (release / "reproduce.json").write_text(
        json.dumps(std_repro_payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    artifacts = collect_release_artifacts(release)
    metadata = {
        "schema_version": 1,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "workflow": ctx["workflow"],
        "device": ctx["device"],
        "source": ctx["source"],
        "manager": ctx["manager"],
        "features": ctx["features"],
        "toolchain": ctx["compiler"],
        "build": ctx["build"],
        "reproduce": std_repro_payload,
        "artifacts": artifacts,
    }
    (release / "build-manifest.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    zip_sum = sha256(zip_path)
    build_info_text = format_build_info(ctx, env, args.zip_name, zip_sum)
    (release / "build-info.txt").write_text(build_info_text + "\n", encoding="utf-8")

    if args.step_summary:
        write_standard_step_summary(
            release,
            ctx,
            artifacts,
            zip_path,
            zip_sum,
            build_info_text,
            std_repro_md,
            args.menu_variants,
            Path(args.step_summary),
        )


if __name__ == "__main__":
    main()
