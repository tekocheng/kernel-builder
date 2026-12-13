#!/usr/bin/env python3
"""Generate or update a device profile (.env) from a template and sync workflows, Bot, and Hub."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import manage_root_manager as mrm  # noqa: E402

CODENAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
SINGLE_WORD_RE = re.compile(r"^[A-Za-z0-9._/@+-]+$")
ARCH_CHOICES = frozenset({"arm64", "arm", "x86_64"})
DEVICE_WORKFLOWS = (
    "build-aospa.yml",
    "build-aosp.yml",
    "build-custom.yml",
    "auto-build.yml",
    "dry-run.yml",
    "preflight.yml",
)


class DeviceToolError(ValueError):
    """Raised on invalid device profile parameters or template configuration."""


def load_device_templates(templates_file: Path | None = None) -> dict[str, dict[str, Any]]:
    path = templates_file or (ROOT / "config" / "device-templates.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DeviceToolError(f"Unable to read device templates from {path}: {exc}") from exc
    if not isinstance(data, dict) or not data:
        raise DeviceToolError(f"{path} must contain a non-empty JSON object of templates")
    return data


def _sanitize_value(raw: str, field: str, *, allow_spaces: bool = False) -> str:
    val = str(raw or "").strip()
    if any(ch in val for ch in '\x00\r\n\t"\'`$\\;'):
        raise DeviceToolError(f"Field '{field}' contains disallowed characters: {raw!r}")
    if not allow_spaces and any(ch.isspace() for ch in val):
        raise DeviceToolError(f"Field '{field}' must not contain whitespace: {raw!r}")
    return val


def render_device_env(
    *,
    codename: str,
    display_name: str,
    alt_codename: str,
    arch: str,
    defconfig_single: str,
    gki_fragments: str,
    susfs_branch: str,
    anykernel_repo: str,
    anykernel_ref: str,
    build_user: str,
    build_host: str,
    template_id: str,
) -> str:
    header = f"# {display_name} ({codename}) — generated from template '{template_id}'."
    lines = [
        header,
        f"ARCH={arch}",
        f"DEVICE_NAME_1={codename}",
        f"DEVICE_NAME_2={alt_codename or codename}",
        f"DEFCONFIG_SINGLE={defconfig_single}",
    ]
    if gki_fragments:
        lines.append(f'GKI_FRAGMENTS="{gki_fragments}"')
    else:
        lines.append('GKI_FRAGMENTS=""')
    lines.extend(
        [
            f"SUSFS_BRANCH={susfs_branch}",
            f"ANYKERNEL_REPO={anykernel_repo}",
            f"ANYKERNEL_REF={anykernel_ref}",
            f"KBUILD_BUILD_USER={build_user}",
            f"KBUILD_BUILD_HOST={build_host}",
        ]
    )
    return "\n".join(lines) + "\n"


def _sync_js_string_array(path: Path, const_name: str, item: str) -> bool:
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(rf"(const\s+{re.escape(const_name)}\s*=\s*\[)([^\]]*)(\];)")
    m = pattern.search(text)
    if not m:
        return False
    existing = re.findall(r'"([^"]+)"', m.group(2))
    if item in existing:
        return False
    merged = sorted({*existing, item})
    if "marble" in merged:
        merged = ["marble", *[x for x in merged if x != "marble"]]
    formatted = ", ".join(f'"{x}"' for x in merged)
    updated = text[: m.start()] + f"{m.group(1)}{formatted}{m.group(3)}" + text[m.end() :]
    path.write_text(updated, encoding="utf-8")
    return True


def _sync_hub_device_select(index_path: Path, codename: str) -> bool:
    if not index_path.is_file():
        return False
    text = index_path.read_text(encoding="utf-8")
    changed = False
    for select_id in ("cmp-device", "wiz-device"):
        m = re.search(rf'(<select\s+id="{re.escape(select_id)}"[^>]*>)(.*?)(</select>)', text, re.S)
        if not m or f'value="{codename}"' in m.group(2):
            continue
        indent_m = re.search(r"\n([ \t]+)<option\b", m.group(2))
        indent = indent_m.group(1) if indent_m else "              "
        insertion = f'{indent}<option value="{codename}">{codename}</option>\n'
        inner = m.group(2).rstrip("\n") + "\n" + insertion + indent[:-2]
        text = text[: m.start()] + m.group(1) + inner + m.group(3) + text[m.end() :]
        changed = True
    if changed:
        index_path.write_text(text, encoding="utf-8")
    return changed


def add_or_update_device(
    *,
    root: Path,
    codename: str,
    template: str = "sm8450-gki-5.10",
    display_name: str = "",
    alt_codename: str = "",
    arch: str = "",
    defconfig_single: str = "",
    gki_fragments: str = "",
    susfs_branch: str = "",
    anykernel_repo: str = "",
    anykernel_ref: str = "",
    build_user: str = "",
    build_host: str = "",
    templates_file: Path | None = None,
) -> dict[str, Any]:
    clean_code = codename.strip().lower()
    if not CODENAME_RE.fullmatch(clean_code):
        raise DeviceToolError(f"Invalid device codename {codename!r}: use lowercase letters, digits, dashes, or underscores")

    templates = load_device_templates(templates_file or (root / "config" / "device-templates.json"))
    if template not in templates:
        raise DeviceToolError(f"Unknown template {template!r}; choices: {', '.join(sorted(templates))}")
    tpl = templates[template]

    def _expand(val: str) -> str:
        return val.replace("{codename}", clean_code)

    final_arch = _sanitize_value(arch or str(tpl.get("arch") or "arm64"), "arch")
    if final_arch not in ARCH_CHOICES:
        raise DeviceToolError(f"Unsupported ARCH {final_arch!r}; choices: {', '.join(sorted(ARCH_CHOICES))}")

    final_alt = _sanitize_value(alt_codename or clean_code, "alt_codename")
    final_defconfig = _sanitize_value(
        defconfig_single if defconfig_single.strip() else _expand(str(tpl.get("defconfig_single") or f"{clean_code}_defconfig")),
        "defconfig_single",
    )
    raw_frags = gki_fragments.strip() if gki_fragments.strip() else _expand(str(tpl.get("gki_fragments") or ""))
    if raw_frags.lower() in {"none", "-"}:
        raw_frags = ""
    final_frags = _sanitize_value(raw_frags, "gki_fragments", allow_spaces=True)
    if not final_defconfig and not final_frags:
        raise DeviceToolError("Device must define at least defconfig_single or gki_fragments")

    final_susfs = _sanitize_value(susfs_branch or str(tpl.get("susfs_branch") or "gki-android12-5.10"), "susfs_branch")
    final_ak_repo = _sanitize_value(anykernel_repo or str(tpl.get("anykernel_repo") or "https://github.com/osm0sis/AnyKernel3.git"), "anykernel_repo")
    if not final_ak_repo.startswith(("https://", "git@")):
        raise DeviceToolError(f"anykernel_repo must start with https:// or git@, got {final_ak_repo!r}")
    final_ak_ref = _sanitize_value(anykernel_ref or str(tpl.get("anykernel_ref") or "master"), "anykernel_ref")
    final_user = _sanitize_value(build_user or str(tpl.get("build_user") or "tekocheng"), "build_user")
    final_host = _sanitize_value(build_host or str(tpl.get("build_host") or "build-host"), "build_host")
    final_display = (display_name.strip() or clean_code).replace("\n", " ").replace("\r", " ")

    dev_dir = root / "config" / "devices"
    dev_dir.mkdir(parents=True, exist_ok=True)
    if (dev_dir / f"{clean_code}.conf").is_file():
        raise DeviceToolError(f"Device '{clean_code}' already has a .conf file; edit it directly instead of creating a duplicate .env")

    env_path = dev_dir / f"{clean_code}.env"
    is_update = env_path.is_file()
    env_content = render_device_env(
        codename=clean_code,
        display_name=final_display,
        alt_codename=final_alt,
        arch=final_arch,
        defconfig_single=final_defconfig,
        gki_fragments=final_frags,
        susfs_branch=final_susfs,
        anykernel_repo=final_ak_repo,
        anykernel_ref=final_ak_ref,
        build_user=final_user,
        build_host=final_host,
        template_id=template,
    )
    env_path.write_text(env_content, encoding="utf-8")

    touched = [f"config/devices/{clean_code}.env"]
    for wf_name in DEVICE_WORKFLOWS:
        wf_path = root / ".github" / "workflows" / wf_name
        if wf_path.is_file():
            new_txt, changed = mrm._insert_yaml_choice(wf_path.read_text(encoding="utf-8"), "device", clean_code)
            if changed:
                wf_path.write_text(new_txt, encoding="utf-8")
                touched.append(f".github/workflows/{wf_name}")

    worker_path = root / "bot" / "worker.js"
    if _sync_js_string_array(worker_path, "DEVICES", clean_code):
        touched.append("bot/worker.js")

    hub_js = root / "docs" / "app.js"
    if _sync_js_string_array(hub_js, "FALLBACK_DEVICES", clean_code):
        touched.append("docs/app.js")

    hub_html = root / "docs" / "index.html"
    if _sync_hub_device_select(hub_html, clean_code):
        touched.append("docs/index.html")

    return {
        "codename": clean_code,
        "display_name": final_display,
        "template": template,
        "is_update": is_update,
        "env_content": env_content,
        "touched_files": touched,
    }


def render_pr_body(result: dict[str, Any], *, run_url: str = "") -> str:
    verb = "Update" if result["is_update"] else "Add"
    lines = [
        f"## {verb} Device Profile: `{result['codename']}` ({result['display_name']})",
        "",
        f"- **Template**: `{result['template']}`",
        f"- **Config file**: `config/devices/{result['codename']}.env`",
        "",
        "### Generated Profile",
        "```ini",
        result["env_content"].rstrip("\n"),
        "```",
        "",
        "### Synchronized Files",
    ]
    lines.extend(f"- `{rel}`" for rel in result["touched_files"])
    lines.append("")
    if run_url:
        lines.append(f"Triggered by workflow run: {run_url}")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--list-templates", action="store_true")
    parser.add_argument("--codename", default="")
    parser.add_argument("--display-name", default="")
    parser.add_argument("--alt-codename", default="")
    parser.add_argument("--template", default="sm8450-gki-5.10")
    parser.add_argument("--arch", default="")
    parser.add_argument("--defconfig-single", default="")
    parser.add_argument("--gki-fragments", default="")
    parser.add_argument("--susfs-branch", default="")
    parser.add_argument("--anykernel-repo", default="")
    parser.add_argument("--anykernel-ref", default="")
    parser.add_argument("--build-user", default="")
    parser.add_argument("--build-host", default="")
    parser.add_argument("--pr-body-out", type=Path, default=None)
    parser.add_argument("--files-out", type=Path, default=None)
    parser.add_argument("--run-url", default="")
    args = parser.parse_args(argv)

    try:
        if args.list_templates:
            templates = load_device_templates(args.root / "config" / "device-templates.json")
            for key, entry in templates.items():
                print(f"{key}\t{entry.get('display', '')}\t{entry.get('susfs_branch', '')}")
            return 0
        if not args.codename.strip():
            parser.error("--codename is required unless --list-templates is set")

        res = add_or_update_device(
            root=args.root,
            codename=args.codename,
            template=args.template,
            display_name=args.display_name,
            alt_codename=args.alt_codename,
            arch=args.arch,
            defconfig_single=args.defconfig_single,
            gki_fragments=args.gki_fragments,
            susfs_branch=args.susfs_branch,
            anykernel_repo=args.anykernel_repo,
            anykernel_ref=args.anykernel_ref,
            build_user=args.build_user,
            build_host=args.build_host,
        )
    except DeviceToolError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    body = render_pr_body(res, run_url=args.run_url)
    print(body)
    if args.pr_body_out is not None:
        args.pr_body_out.parent.mkdir(parents=True, exist_ok=True)
        args.pr_body_out.write_text(body, encoding="utf-8")
    if args.files_out is not None:
        args.files_out.parent.mkdir(parents=True, exist_ok=True)
        args.files_out.write_text("\n".join(res["touched_files"]) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
