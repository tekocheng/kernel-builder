#!/usr/bin/env python3
"""Add or update a root manager across repo configs, workflows, actions, Web Hub, and Bot.

Pre-flight checks upstream GitHub reachability, verifies ``setup`` passes ``bash -n``,
auto-detects whether ``kernel/Kconfig`` natively defines ``config KSU_SUSFS``, enforces
GitHub Actions' 25-input dispatch limit, and writes a clean PR description.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import gh_http  # noqa: E402

USER_AGENT = "kernel-builder-add-manager/1.0"
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ALIAS_RE = re.compile(r"^[a-z0-9-]+$")
REF_RE = re.compile(r"^[A-Za-z0-9_.][A-Za-z0-9_./+-]*$")


class ManagerToolError(ValueError):
    """Raised on invalid manager inputs or failed upstream verification."""


def _default_getter(url: str, *, headers: dict[str, str] | None = None) -> str:
    return gh_http.http_get_text(url, headers=headers, timeout=20, user_agent=USER_AGENT)


def validate_inputs(
    *,
    key: str,
    display: str,
    repo: str,
    ref: str,
    susfs_ref: str,
    setup: str,
    aliases: list[str],
    apk: str,
) -> None:
    if not KEY_RE.fullmatch(key) or key in {"none", "all"}:
        raise ManagerToolError(f"Invalid manager key {key!r}: use 2-32 lowercase letters, digits, and dashes")
    if not display.strip() or any(c in display for c in "\r\n\"'"):
        raise ManagerToolError(f"Invalid display name: {display!r}")
    if not REPO_RE.fullmatch(repo):
        raise ManagerToolError(f"Invalid GitHub repo {repo!r}: expected owner/repo")
    if not REF_RE.fullmatch(ref):
        raise ManagerToolError(f"Invalid ref {ref!r}")
    if susfs_ref and not REF_RE.fullmatch(susfs_ref):
        raise ManagerToolError(f"Invalid susfs_ref {susfs_ref!r}")
    if not setup.strip() or setup.startswith("/") or ".." in Path(setup).parts:
        raise ManagerToolError(f"Invalid setup script path {setup!r}")
    for al in aliases:
        if not ALIAS_RE.fullmatch(al) or al in {"none", "all"}:
            raise ManagerToolError(f"Invalid alias {al!r}")
    if apk and not apk.startswith("https://"):
        raise ManagerToolError(f"apk URL must start with https:// (got {apk!r})")


def probe_upstream_manager(
    *,
    repo: str,
    ref: str,
    susfs_ref: str,
    setup: str,
    token: str = "",
    getter: Callable[..., str] = _default_getter,
) -> dict[str, Any]:
    """Verify repo/branch existence, setup.sh bash syntax, and builtin KSU_SUSFS detection."""
    headers = gh_http.github_headers(token, user_agent=USER_AGENT)
    probe: dict[str, Any] = {
        "ref_sha": "",
        "susfs_ref_sha": "",
        "setup_valid": False,
        "builtin_susfs": False,
    }
    try:
        enc_ref = urllib.parse.quote(ref, safe="")
        c_data = json.loads(getter(f"https://api.github.com/repos/{repo}/commits/{enc_ref}", headers=headers))
        sha = str(c_data.get("sha") or "")
        if not sha:
            raise ManagerToolError(f"Upstream commit lookup returned empty SHA for {repo}@{ref}")
        probe["ref_sha"] = sha[:12]
    except ManagerToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ManagerToolError(f"Unable to resolve upstream {repo}@{ref}: {exc}") from exc

    check_ref = susfs_ref or ref
    if susfs_ref and susfs_ref != ref:
        try:
            enc_sref = urllib.parse.quote(susfs_ref, safe="")
            sc_data = json.loads(getter(f"https://api.github.com/repos/{repo}/commits/{enc_sref}", headers=headers))
            probe["susfs_ref_sha"] = str(sc_data.get("sha") or "")[:12]
        except Exception as exc:  # noqa: BLE001
            raise ManagerToolError(f"Unable to resolve upstream susfs_ref {repo}@{susfs_ref}: {exc}") from exc

    raw_setup_url = f"https://raw.githubusercontent.com/{repo}/{urllib.parse.quote(ref, safe='')}/{setup.lstrip('/')}"
    try:
        script_text = getter(raw_setup_url, headers={"User-Agent": USER_AGENT})
    except Exception as exc:  # noqa: BLE001
        raise ManagerToolError(f"Unable to download {setup} from {repo}@{ref}: {exc}") from exc

    proc = subprocess.run(["bash", "-n"], input=script_text, capture_output=True, text=True)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "bash -n failed").strip().splitlines()[0]
        raise ManagerToolError(f"{setup} at {repo}@{ref} failed bash -n: {err}")
    probe["setup_valid"] = True

    kconfig_url = f"https://raw.githubusercontent.com/{repo}/{urllib.parse.quote(check_ref, safe='')}/kernel/Kconfig"
    try:
        kc_text = getter(kconfig_url, headers={"User-Agent": USER_AGENT})
        probe["builtin_susfs"] = bool(re.search(r"^config\s+KSU_SUSFS\b", kc_text, re.M))
    except Exception:  # noqa: BLE001
        probe["builtin_susfs"] = False

    return probe


def _insert_yaml_choice(text: str, input_name: str, option: str) -> tuple[str, bool]:
    pattern = re.compile(
        rf"(?ms)(^      {re.escape(input_name)}:\n(?:        [^\n]*\n)*?        options:\n)((?:          - [^\n]+\n)+)"
    )
    m = pattern.search(text)
    if not m:
        return text, False
    opts_block = m.group(2)
    existing = re.findall(r"^          -\s+([^\s#]+)\s*$", opts_block, re.M)
    if option in existing:
        return text, False
    new_block = opts_block + f"          - {option}\n"
    return text[: m.start(2)] + new_block + text[m.end(2) :], True


def _count_dispatch_inputs(text: str) -> int:
    m = re.search(r"(?ms)^  workflow_dispatch:\n    inputs:\n(.*?)(?=^ {0,4}\S|\Z)", text)
    if not m:
        return 0
    return len(re.findall(r"(?m)^      ([A-Za-z_][A-Za-z0-9_]*):\s*$", m.group(1)))


def _add_checkbox_to_build_workflow(
    wf_path: Path,
    *,
    key: str,
    display: str,
) -> tuple[bool, str]:
    text = wf_path.read_text(encoding="utf-8")
    cb_name = f"build_{key.replace('-', '_')}"
    env_name = f"BUILD_{key.upper().replace('-', '_')}"
    if re.search(rf"(?m)^      {re.escape(cb_name)}:\s*$", text):
        return False, f"{wf_path.name}: already has {cb_name}"

    cur_count = _count_dispatch_inputs(text)
    if cur_count >= 25:
        return False, f"{wf_path.name}: skipped checkbox (already at GitHub 25/25 input limit)"

    # Insert checkbox right after build_bakasu (or last build_* manager checkbox).
    cb_matches = list(
        re.finditer(
            r"(?ms)^      build_(?:kernelsu|kernelsu_next|sukisu_nova|bakasu|[a-z0-9_]+):\n(?:        [^\n]+\n)+",
            text,
        )
    )
    if not cb_matches:
        raise ManagerToolError(f"Could not find manager checkbox block in {wf_path.name}")
    last_cb = cb_matches[-1]
    snippet = (
        f"      {cb_name}:\n"
        f'        description: "Include {display}"\n'
        f"        type: boolean\n"
        f"        default: false\n"
    )
    text = text[: last_cb.end()] + snippet + text[last_cb.end() :]

    # Wire env var in normalize-managers step right after BUILD_BAKASU (or last BUILD_* line).
    env_matches = list(re.finditer(r"(?m)^          BUILD_[A-Z0-9_]+: \$\{\{ inputs\.build_[a-z0-9_]+ \}\}\n", text))
    if not env_matches:
        raise ManagerToolError(f"Could not find BUILD_* env block in {wf_path.name}")
    last_env = env_matches[-1]
    env_line = f"          {env_name}: ${{{{ inputs.{cb_name} }}}}\n"
    text = text[: last_env.end()] + env_line + text[last_env.end() :]

    wf_path.write_text(text, encoding="utf-8")
    return True, f"{wf_path.name}: added {cb_name} ({cur_count + 1}/25 inputs)"


def _update_build_menu_action(action_path: Path, *, key: str, display: str, builtin_susfs: bool) -> bool:
    text = action_path.read_text(encoding="utf-8")
    if f",{key}," in text:
        return False
    anchor = "    - name: Package Menu ZIP & Metadata\n"
    if anchor not in text:
        raise ManagerToolError(f"Anchor not found in {action_path}")
    b_str = "true" if builtin_susfs else "false"
    block = (
        f"    - name: Build {display}\n"
        f"      if: ${{{{ contains(format(',{{0}},', inputs.managers), ',{key},') }}}}\n"
        f"      uses: ./.github/actions/build-menu-variant\n"
        f"      with:\n"
        f"        manager: {key}\n"
        f'        susfs: "false"\n'
        f'        builtin_susfs: "{b_str}"\n\n'
        f"    - name: Build {display} + SUSFS\n"
        f"      if: ${{{{ contains(format(',{{0}},', inputs.managers), ',{key},') && inputs.susfs != 'none' }}}}\n"
        f"      uses: ./.github/actions/build-menu-variant\n"
        f"      with:\n"
        f"        manager: {key}\n"
        f'        susfs: "true"\n'
        f'        builtin_susfs: "{b_str}"\n\n'
    )
    text = text.replace(anchor, block + anchor, 1)
    action_path.write_text(text, encoding="utf-8")
    return True


def _update_docs_index(docs_index: Path, *, key: str, display: str) -> bool:
    if not docs_index.is_file():
        return False
    text = docs_index.read_text(encoding="utf-8")
    if f'value="{key}"' in text:
        return False
    anchor = '              <option value="bakasu">BakaSU</option>\n'
    if anchor not in text:
        return False
    text = text.replace(anchor, anchor + f'              <option value="{key}">{display}</option>\n', 1)
    docs_index.write_text(text, encoding="utf-8")
    return True


def _update_bot_worker(worker_path: Path, *, key: str, display: str, aliases: list[str]) -> bool:
    if not worker_path.is_file():
        return False
    text = worker_path.read_text(encoding="utf-8")
    if f'key: "{key}"' in text:
        return False
    # 1. Add to DRYRUN_MANAGERS array
    m_dr = re.search(r'(const DRYRUN_MANAGERS = \[)([^\]]+)(\];)', text)
    if m_dr and f'"{key}"' not in m_dr.group(2):
        text = text[: m_dr.start(2)] + m_dr.group(2) + f', "{key}"' + text[m_dr.end(2) :]
    # 2. Add to managerLabel map
    m_lbl = re.search(r'(    bakasu: "BakaSU",\n)', text)
    if m_lbl and f'"{key}"' not in text[m_lbl.start() - 150 : m_lbl.end() + 150]:
        prop = f'"{key}"' if "-" in key else key
        text = text[: m_lbl.end()] + f'    {prop}: "{display}",\n' + text[m_lbl.end() :]
    worker_path.write_text(text, encoding="utf-8")
    return True


def add_or_update_manager(
    *,
    root: Path,
    key: str,
    display: str,
    repo: str,
    ref: str,
    susfs_ref: str = "",
    setup: str = "kernel/setup.sh",
    aliases: list[str] | None = None,
    apk: str = "",
    susfs_supported: bool = True,
    notes: str = "",
    include_lkm: bool = False,
    lkm_variant_name: str = "",
    skip_probe: bool = False,
    token: str = "",
    getter: Callable[..., str] = _default_getter,
) -> dict[str, Any]:
    alias_list = [a.strip().lower() for a in (aliases or []) if a.strip()]
    validate_inputs(
        key=key,
        display=display,
        repo=repo,
        ref=ref,
        susfs_ref=susfs_ref,
        setup=setup,
        aliases=alias_list,
        apk=apk,
    )

    managers_path = root / "config" / "managers.json"
    managers = json.loads(managers_path.read_text(encoding="utf-8"))
    existing_names = {k for k in managers if k != key}
    for k, v in managers.items():
        if k == key:
            continue
        for al in v.get("aliases") or []:
            existing_names.add(str(al).lower())
    for al in alias_list:
        if al in existing_names:
            raise ManagerToolError(f"Alias {al!r} is already used by another manager")

    probe = (
        {"ref_sha": "skipped", "susfs_ref_sha": "", "setup_valid": True, "builtin_susfs": True}
        if skip_probe
        else probe_upstream_manager(
            repo=repo,
            ref=ref,
            susfs_ref=susfs_ref,
            setup=setup,
            token=token,
            getter=getter,
        )
    )

    entry: dict[str, Any] = {}
    if alias_list:
        entry["aliases"] = alias_list
    entry["display"] = display
    entry["repo"] = repo
    if apk:
        entry["apk"] = apk
    entry["ref"] = ref
    if susfs_ref:
        entry["susfs_ref"] = susfs_ref
    entry["setup"] = setup
    entry["susfs"] = bool(susfs_supported)
    if notes.strip():
        entry["notes"] = notes.strip()
    elif probe["builtin_susfs"]:
        entry["notes"] = f"Upstream {susfs_ref or ref} carries manager-side KSU_SUSFS."

    is_update = key in managers
    managers[key] = entry
    managers_path.write_text(json.dumps(managers, indent=2) + "\n", encoding="utf-8")

    touched: list[str] = ["config/managers.json"]
    notes_log: list[str] = []

    cb_name = f"build_{key.replace('-', '_')}"
    workflows_with_checkbox: set[str] = set()
    for wf_name in ("build-aospa.yml", "build-aosp.yml", "build-custom.yml"):
        wf_path = root / ".github" / "workflows" / wf_name
        if wf_path.is_file():
            changed, msg = _add_checkbox_to_build_workflow(wf_path, key=key, display=display)
            notes_log.append(msg)
            if changed:
                touched.append(f".github/workflows/{wf_name}")
            if re.search(rf"(?m)^      {re.escape(cb_name)}:\s*$", wf_path.read_text(encoding="utf-8")):
                workflows_with_checkbox.add(wf_name)

    # Update config/presets.json only for workflows that actually declare the new manager checkbox.
    presets_path = root / "config" / "presets.json"
    if presets_path.is_file() and workflows_with_checkbox:
        presets_doc = json.loads(presets_path.read_text(encoding="utf-8"))
        changed_presets = False
        for p in presets_doc.get("presets") or []:
            if p.get("workflow") in workflows_with_checkbox:
                inps = p.get("inputs") or {}
                if cb_name not in inps:
                    inps[cb_name] = "false"
                    changed_presets = True
        if changed_presets:
            presets_path.write_text(json.dumps(presets_doc, indent=2) + "\n", encoding="utf-8")
            touched.append("config/presets.json")

    for choice_wf in ("auto-build.yml", "dry-run.yml"):
        wf_path = root / ".github" / "workflows" / choice_wf
        if wf_path.is_file():
            new_txt, changed = _insert_yaml_choice(wf_path.read_text(encoding="utf-8"), "manager", key)
            if changed:
                wf_path.write_text(new_txt, encoding="utf-8")
                touched.append(f".github/workflows/{choice_wf}")

    menu_act = root / ".github" / "actions" / "build-menu-kernel" / "action.yml"
    if menu_act.is_file() and _update_build_menu_action(
        menu_act, key=key, display=display, builtin_susfs=bool(probe["builtin_susfs"])
    ):
        touched.append(".github/actions/build-menu-kernel/action.yml")

    if include_lkm:
        lkm_cfg_path = root / "config" / "aospa-lkm.json"
        lkm_wf_path = root / ".github" / "workflows" / "build-aospa-lkm.yml"
        if lkm_cfg_path.is_file():
            lkm_cfg = json.loads(lkm_cfg_path.read_text(encoding="utf-8"))
            vname = (lkm_variant_name.strip() or display.replace(" ", "-"))
            lkm_cfg.setdefault("variants", {})[vname] = {"repo": repo, "branch": ref}
            lkm_cfg_path.write_text(json.dumps(lkm_cfg, indent=2) + "\n", encoding="utf-8")
            touched.append("config/aospa-lkm.json")
            if lkm_wf_path.is_file():
                wf_txt = lkm_wf_path.read_text(encoding="utf-8")
                if f"          - {vname}\n" not in wf_txt and "          - NoMount-only\n" in wf_txt:
                    wf_txt = wf_txt.replace(
                        "          - NoMount-only\n",
                        f"          - {vname}\n          - NoMount-only\n",
                        1,
                    )
                    lkm_wf_path.write_text(wf_txt, encoding="utf-8")
                    touched.append(".github/workflows/build-aospa-lkm.yml")

    if _update_docs_index(root / "docs" / "index.html", key=key, display=display):
        touched.append("docs/index.html")
    if _update_bot_worker(root / "bot" / "worker.js", key=key, display=display, aliases=alias_list):
        touched.append("bot/worker.js")

    return {
        "action": "updated" if is_update else "added",
        "key": key,
        "display": display,
        "probe": probe,
        "touched_files": touched,
        "notes": notes_log,
    }


def render_pr_body(result: dict[str, Any], run_url: str = "") -> str:
    probe = result["probe"]
    lines = [
        f"Automated PR to {result['action']} root manager **`{result['key']}`** ({result['display']}).",
        "",
        "### Upstream Pre-Flight Verification",
        f"- Upstream ref SHA: `{probe.get('ref_sha') or 'n/a'}`",
        f"- `setup.sh` syntax (`bash -n`): `{'PASS' if probe.get('setup_valid') else 'FAIL'}`",
        f"- Builtin `config KSU_SUSFS` detected: `{'yes' if probe.get('builtin_susfs') else 'no'}`",
        "",
        "### Files Updated",
        *[f"- `{f}`" for f in result["touched_files"]],
        "",
    ]
    if result.get("notes"):
        lines.append("### Workflow Notes")
        lines.extend(f"- {n}" for n in result["notes"])
        lines.append("")
    if run_url:
        lines.append(f"Triggered by workflow run: {run_url}")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--key", required=True)
    parser.add_argument("--display", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--ref", default="main")
    parser.add_argument("--susfs-ref", default="")
    parser.add_argument("--setup", default="kernel/setup.sh")
    parser.add_argument("--aliases", default="", help="Comma-separated short aliases")
    parser.add_argument("--apk", default="")
    parser.add_argument("--susfs", default="true", help="true or false")
    parser.add_argument("--notes", default="")
    parser.add_argument("--include-lkm", action="store_true")
    parser.add_argument("--lkm-variant-name", default="")
    parser.add_argument("--skip-probe", action="store_true")
    parser.add_argument("--pr-body-out", type=Path, default=None)
    parser.add_argument("--files-out", type=Path, default=None)
    parser.add_argument("--run-url", default="")
    args = parser.parse_args(argv)

    aliases = [t.strip() for t in re.split(r"[,\s]+", args.aliases) if t.strip()]
    try:
        res = add_or_update_manager(
            root=args.root.resolve(),
            key=args.key.strip().lower(),
            display=args.display.strip(),
            repo=args.repo.strip(),
            ref=args.ref.strip(),
            susfs_ref=args.susfs_ref.strip(),
            setup=args.setup.strip(),
            aliases=aliases,
            apk=args.apk.strip(),
            susfs_supported=args.susfs.strip().lower() in {"true", "1", "yes"},
            notes=args.notes,
            include_lkm=args.include_lkm,
            lkm_variant_name=args.lkm_variant_name,
            skip_probe=args.skip_probe,
            token=gh_http.env_github_token(),
        )
    except ManagerToolError as exc:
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
