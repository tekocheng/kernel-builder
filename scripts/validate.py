#!/usr/bin/env python3
"""Validate repository configuration against the workflow's exposed choices."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANAGER_FIELDS = {"aliases", "display", "repo", "ref", "setup", "susfs", "susfs_ref", "notes", "apk"}


class ValidationError(Exception):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"Unable to read valid JSON from {path.relative_to(ROOT)}: {exc}") from exc
    require(isinstance(value, dict), f"{path.relative_to(ROOT)} must contain a JSON object")
    return value


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        require(bool(re.fullmatch(r"[A-Z][A-Z0-9_]*", key)), f"Invalid env key at {path.relative_to(ROOT)}:{number}")
        require(key not in values, f"Duplicate env key '{key}' at {path.relative_to(ROOT)}:{number}")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        require(not any(c in value for c in "\x00\n\r\t"), f"Control character in {key} at {path.relative_to(ROOT)}:{number}")
        values[key] = value
    return values


def section_inputs(text: str, section: str, label: str) -> list[str]:
    """Names of the inputs declared under `on.<section>` (workflow_dispatch or workflow_call)."""
    match = re.search(rf"(?ms)^  {section}:\n    inputs:\n(.*?)(?=^ {{0,4}}\S|\Z)", text)
    require(match is not None, f"{label} must declare {section} inputs")
    return re.findall(r"(?m)^      ([A-Za-z_][A-Za-z0-9_]*):\s*$", match.group(1))


def workflow_choice_options(text: str, input_name: str) -> list[str]:
    match = re.search(r"(?ms)^  workflow_dispatch:\n    inputs:\n(.*?)(?=^ {0,4}\S|\Z)", text)
    lines = match.group(1).splitlines() if match else text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if re.match(rf"^      {re.escape(input_name)}:\s*$", line):
            start = index
            break
    require(start is not None, f"Workflow is missing input '{input_name}'")
    end = len(lines)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if re.match(r"^      [A-Za-z0-9_-]+:\s*$", line) or (line.strip() and not line.startswith("      ")):
            end = index
            break
    section = lines[start:end]
    type_choice = any(re.match(r"^        type:\s*choice\s*$", line) for line in section)
    if not type_choice:
        return []
    options_at = next((i for i, line in enumerate(section) if re.match(r"^        options:\s*$", line)), None)
    require(options_at is not None, f"Choice input '{input_name}' has no options list")
    result: list[str] = []
    for line in section[options_at + 1:]:
        match = re.match(r"^          -\s+([^\s#]+)\s*$", line)
        if match:
            result.append(match.group(1))
        elif line.strip() and not line.startswith("          "):
            break
    return result


def validate() -> list[str]:
    sources = read_json(ROOT / "config" / "sources.json")
    managers = read_json(ROOT / "config" / "managers.json")
    toolchains = read_json(ROOT / "config" / "toolchains.json")
    patch = read_json(ROOT / "config" / "patch.json")
    runner = read_json(ROOT / "config" / "runner.json")
    kconfig_presets = read_json(ROOT / "config" / "kconfig-presets.json")

    require(bool(kconfig_presets), "config/kconfig-presets.json must define at least one preset")
    kconfig_directive_re = re.compile(
        r'^CONFIG_([A-Z][A-Z0-9_]{0,127})=(y|n|m|[0-9]+|0x[0-9a-fA-F]+|"[^"\\$`\r\n]*")$'
    )
    for preset_name, preset_entry in kconfig_presets.items():
        require(
            bool(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", preset_name)),
            f"config/kconfig-presets.json has invalid preset name '{preset_name}'",
        )
        require(isinstance(preset_entry, dict), f"config/kconfig-presets.json preset '{preset_name}' must be an object")
        opts = preset_entry.get("options")
        incs = preset_entry.get("includes")
        require(
            (isinstance(opts, dict) and bool(opts)) or (isinstance(incs, list) and bool(incs)),
            f"config/kconfig-presets.json preset '{preset_name}' needs a non-empty 'options' object or 'includes' list",
        )
        if opts is not None:
            require(isinstance(opts, dict), f"config/kconfig-presets.json preset '{preset_name}' options must be an object")
            for sym, val in opts.items():
                require(isinstance(sym, str) and isinstance(val, str), f"config/kconfig-presets.json preset '{preset_name}' option must map string to string")
                clean_sym = sym[7:] if sym.startswith("CONFIG_") else sym
                require(
                    bool(kconfig_directive_re.fullmatch(f"CONFIG_{clean_sym}={val}")),
                    f"config/kconfig-presets.json preset '{preset_name}' has invalid directive CONFIG_{clean_sym}={val}",
                )
        if incs is not None:
            require(
                isinstance(incs, list) and bool(incs) and all(isinstance(item, str) for item in incs),
                f"config/kconfig-presets.json preset '{preset_name}' includes must be a non-empty list of preset names",
            )
            for dep in incs:
                require(
                    dep in kconfig_presets,
                    f"config/kconfig-presets.json preset '{preset_name}' includes unknown preset '{dep}'",
                )
    # Detect circular includes across kconfig preset bundles.
    visiting: set[str] = set()
    visited: set[str] = set()

    def _walk_preset(name: str) -> None:
        if name in visited:
            return
        require(name not in visiting, f"config/kconfig-presets.json has circular preset include involving '{name}'")
        visiting.add(name)
        for dep in kconfig_presets[name].get("includes") or []:
            _walk_preset(dep)
        visiting.remove(name)
        visited.add(name)

    for preset_name in kconfig_presets:
        _walk_preset(preset_name)

    disk_gib = runner.get("disk_threshold_gib")
    require(isinstance(disk_gib, int) and not isinstance(disk_gib, bool) and disk_gib > 0, "config/runner.json disk_threshold_gib must be a positive integer")
    swap_cfg = runner.get("swap")
    require(isinstance(swap_cfg, dict), "config/runner.json needs a 'swap' object")
    for swap_field in ("size_gb", "size_gb_full_lto", "size_gb_no_lto", "swappiness", "swappiness_full_lto"):
        val = swap_cfg.get(swap_field)
        require(isinstance(val, int) and not isinstance(val, bool) and val >= 0, f"config/runner.json swap.{swap_field} must be a non-negative integer")
    hdiff_cfg = runner.get("hdiffpatch")
    require(isinstance(hdiff_cfg, dict), "config/runner.json needs an 'hdiffpatch' object")
    require(
        isinstance(hdiff_cfg.get("version"), str) and bool(re.fullmatch(r"v[0-9][A-Za-z0-9._-]*", hdiff_cfg["version"])),
        "config/runner.json hdiffpatch.version must look like v4.12.2",
    )
    require(
        isinstance(hdiff_cfg.get("sha256"), str) and bool(re.fullmatch(r"[0-9a-fA-F]{64}", hdiff_cfg["sha256"])),
        "config/runner.json hdiffpatch.sha256 must contain 64 hex characters",
    )
    device_dir = ROOT / "config" / "devices"
    devices: dict[str, dict[str, str]] = {}
    for pattern in ("*.conf", "*.env"):
        for path in sorted(device_dir.glob(pattern)):
            require(path.stem not in devices, f"Duplicate device config for '{path.stem}' (.conf and .env both exist)")
            devices[path.stem] = read_env(path)
    require(bool(devices), "No device .conf or .env files found")

    for key, source in sources.items():
        require(bool(re.fullmatch(r"[a-z0-9][a-z0-9-]*", key)), f"Invalid source key: {key}")
        require(source.get("fetch") in {"git", "manifest"}, f"Source '{key}' has invalid fetch method")
        require(bool(source.get("display")), f"Source '{key}' needs display")
        require(bool(source.get("rom")), f"Source '{key}' needs rom label")
        require(source.get("defconfig_mode", "auto") in {"auto", "single", "gki_fragments"}, f"Source '{key}' has invalid defconfig_mode")
        require(source.get("toolchain", "") in toolchains, f"Source '{key}' refers to unknown toolchain '{source.get('toolchain')}'")
        require(isinstance(source.get("builtin_nomount", False), bool), f"Source '{key}' builtin_nomount must be true or false")
        require(isinstance(source.get("uname_suffix", True), bool), f"Source '{key}' uname_suffix must be true or false")
        if "susfs_branch" in source:
            require(
                isinstance(source["susfs_branch"], str) and bool(re.fullmatch(r"\S+", source["susfs_branch"])),
                f"Source '{key}' susfs_branch must be a non-empty single word",
            )
        for field in ("build_user", "build_host"):
            if field in source:
                require(
                    isinstance(source[field], str) and bool(re.fullmatch(r"\S+", source[field])),
                    f"Source '{key}' {field} must be a non-empty single word",
                )
        if source["fetch"] == "git":
            require(bool(source.get("repo")) and bool(source.get("ref")), f"Git source '{key}' needs repo and ref")
        else:
            # The custom template gets its manifest repository and branch from custom_source at run time.
            template = key == "custom"
            for field in ("manifest_file", "kernel_path") if template else ("manifest_repo", "manifest_ref", "manifest_file", "kernel_path"):
                require(bool(source.get(field)), f"Manifest source '{key}' needs {field}")
            require(not template or not any(source.get(field) for field in ("manifest_repo", "manifest_ref")), "The custom source template must not have a manifest_repo or manifest_ref; custom_source provides them")
        if source.get("defconfig_mode") == "single":
            require(bool(source.get("defconfig")), f"Single-defconfig source '{key}' needs defconfig")
        if source.get("modules_list"):
            require((ROOT / source["modules_list"]).is_file(), f"Source '{key}' modules_list does not exist: {source['modules_list']}")
        for item in source.get("extra", []):
            require(all(item.get(field) for field in ("repo", "ref", "dest")), f"Source '{key}' has an incomplete extra repository entry")
            require(not item["dest"].startswith("/") and "\\" not in item["dest"], f"Source '{key}' has unsafe extra destination '{item['dest']}'")

    for key, manager in managers.items():
        require(bool(re.fullmatch(r"[a-z0-9][a-z0-9-]*", key)), f"Invalid manager key: {key}")
        require(bool(manager.get("display")), f"Manager '{key}' needs display")
        unknown_fields = sorted(set(manager) - MANAGER_FIELDS)
        require(not unknown_fields, f"Manager '{key}' has unknown fields {unknown_fields}; known fields are {sorted(MANAGER_FIELDS)}")
        if manager.get("apk"):
            require(str(manager["apk"]).startswith("https://"), f"Manager '{key}' apk must be an HTTPS URL")
        if key == "none":
            continue
        for field in ("repo", "ref", "setup"):
            require(bool(manager.get(field)), f"Manager '{key}' needs {field}")

    for key, toolchain in toolchains.items():
        require(bool(re.fullmatch(r"[a-z0-9][a-z0-9.-]*", key)), f"Invalid toolchain key: {key}")
        if toolchain.get("git"):
            require(str(toolchain["git"]).startswith("https://"), f"Toolchain '{key}' needs an HTTPS git URL")
            require(not toolchain.get("url"), f"Toolchain '{key}' must use either url or git, not both")
            require(bool(re.fullmatch(r"[A-Za-z0-9._-]+", str(toolchain.get("branch", "")))), f"Toolchain '{key}' needs a valid git branch")
            require(bool(re.fullmatch(r"[A-Za-z0-9._-]+", str(toolchain.get("dir", "")))), f"Toolchain '{key}' needs the clang directory name in 'dir'")
            require(not toolchain.get("sha256"), f"Toolchain '{key}' is a git toolchain, so sha256 does not apply")
        else:
            require(str(toolchain.get("url", "")).startswith("https://"), f"Toolchain '{key}' needs an HTTPS url (or git, branch and dir)")
            require(bool(toolchain.get("sha256")), f"Toolchain '{key}' needs a sha256 checksum pin")
        if "max_jobs" in toolchain:
            require(isinstance(toolchain["max_jobs"], int) and toolchain["max_jobs"] > 0, f"Toolchain '{key}' max_jobs must be a positive integer")
        if "pinned" in toolchain:
            require(isinstance(toolchain["pinned"], bool), f"Toolchain '{key}' pinned must be true or false")
        if toolchain.get("sha256"):
            require(bool(re.fullmatch(r"[0-9a-fA-F]{64}", toolchain["sha256"])), f"Toolchain '{key}' sha256 must contain 64 hex characters")

    for key, device in devices.items():
        require(bool(device.get("ARCH")), f"Device '{key}' needs ARCH")
        require(bool(device.get("DEVICE_NAME_1")), f"Device '{key}' needs DEVICE_NAME_1")
        require(bool(device.get("DEFCONFIG_SINGLE") or device.get("GKI_FRAGMENTS")), f"Device '{key}' needs a defconfig or GKI fragments")
        for field in ("DEVICE_NAME_1", "DEVICE_NAME_2"):
            require(not any(c in device.get(field, "") for c in "\x00\n\r\t"), f"Device '{key}' has an invalid {field}")

    workflow_path = ROOT / ".github" / "workflows" / "build-aospa.yml"
    workflow = workflow_path.read_text(encoding="utf-8")
    aosp_workflow_path = ROOT / ".github" / "workflows" / "build-aosp.yml"
    aosp_workflow = aosp_workflow_path.read_text(encoding="utf-8")
    require(
        not (ROOT / ".github" / "workflows" / "build-advanced.yml").exists(),
        "build-advanced.yml has been replaced by build-aosp.yml; remove build-advanced.yml",
    )
    require("workflow_dispatch:" in workflow and "jobs:" in workflow, "build-aospa.yml must define workflow_dispatch and jobs")
    require("workflow_dispatch:" in aosp_workflow and "jobs:" in aosp_workflow, "build-aosp.yml must define workflow_dispatch and jobs")
    require("workflow_call:" not in re.sub(r"(?m)^\s*#.*$", "", workflow), "build-aospa.yml must not declare workflow_call; all build workflows run standalone")
    require("workflow_call:" not in re.sub(r"(?m)^\s*#.*$", "", aosp_workflow), "build-aosp.yml must not declare workflow_call; all build workflows run standalone")
    # config/patch.json: the SUSFS and NoMount versions the menus offer.
    reserved = {"none", "off", "no", "false", "0", "true", "yes", "on", "1"}
    for kind in ("susfs", "nomount"):
        spec = patch.get(kind)
        require(isinstance(spec, dict), f"config/patch.json needs a '{kind}' object")
        repo = spec.get("repo")
        require(isinstance(repo, str) and repo.startswith(("https://", "git@")), f"config/patch.json: {kind} repo must be an https:// or git@ address")
        channels = spec.get("channels")
        require(isinstance(channels, dict) and bool(channels), f"config/patch.json: {kind} needs at least one channel")
        require(spec.get("default") in channels, f"config/patch.json: the {kind} default must be one of its channels")
        allowed = {"ref", "refs", "ksu_ref", "ksu_refs", "branch", "note"} if kind == "susfs" else {"ref", "note"}
        for name, channel in channels.items():
            where = f"config/patch.json: {kind} channel '{name}'"
            require(re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) is not None, f"{where} has a bad name; use lowercase letters, digits and dashes")
            require(name not in reserved, f"{where} uses a reserved name")
            require(isinstance(channel, dict), f"{where} must be an object")
            require(set(channel) <= allowed, f"{where} has unknown fields {sorted(set(channel) - allowed)}; known fields are {sorted(allowed)}")
            for field in ("ref", "ksu_ref", "branch"):
                if field in channel:
                    require(isinstance(channel[field], str) and re.fullmatch(r"\S*", channel[field]) is not None, f"{where}: {field} must be one word")
            for map_field in ("refs", "ksu_refs"):
                if map_field in channel:
                    require(isinstance(channel[map_field], dict) and bool(channel[map_field]), f"{where}: {map_field} must be a non-empty object")
                    for branch_name, ref_value in channel[map_field].items():
                        require(isinstance(branch_name, str) and bool(re.fullmatch(r"\S+", branch_name)), f"{where}: {map_field} branch '{branch_name}' must be a non-empty single word")
                        require(isinstance(ref_value, str) and bool(re.fullmatch(r"\S+", ref_value)), f"{where}: {map_field}['{branch_name}'] must be a non-empty single word")
            if kind == "nomount":
                require(bool(channel.get("ref")), f"{where} needs a ref")
    patch_choices = {kind: ["none", *patch[kind]["channels"]] for kind in ("susfs", "nomount")}
    expected_choices = {
        "device": sorted(devices),
        # kernel_source=custom has its own workflow (build-custom.yml), so no dropdown lists it.
        "kernel_source": sorted(key for key in sources if key != "custom"),
        "toolchain": sorted(["auto", *toolchains.keys()]),
        "lto": ["full", "none", "thin"],
        "build_scope": ["full", "image-menu", "image-only"],
        "susfs": sorted(patch_choices["susfs"]),
        "nomount": sorted(patch_choices["nomount"]),
    }
    seen_names = {*managers.keys(), "all"}
    for key, entry in managers.items():
        for alias in entry.get("aliases", []):
            require(bool(re.fullmatch(r"[a-z0-9-]+", alias)), f"Manager '{key}' has a bad short name '{alias}'")
            require(alias not in seen_names, f"Short name '{alias}' of manager '{key}' is already used")
            seen_names.add(alias)
    aosp_choices = {
        **expected_choices,
        # aospa-shadedark has its own dedicated workflow (build-aospa.yml), so build-aosp.yml is AOSP-only.
        "kernel_source": sorted(key for key in sources if key not in {"custom", "aospa-shadedark"}),
    }
    for input_name, expected in aosp_choices.items():
        actual = sorted(workflow_choice_options(aosp_workflow, input_name))
        require(actual == expected, f"build-aosp.yml choice '{input_name}' mismatch. Expected {expected}, found {actual}")

    # build-aospa.yml is dedicated to AOSPA (aospa-shadedark) with full multi-manager/menu/full scope and AOSPA uname style.
    for input_name in ("device", "toolchain", "lto", "build_scope", "susfs", "nomount"):
        actual = sorted(workflow_choice_options(workflow, input_name))
        require(
            actual == expected_choices[input_name],
            f"build-aospa.yml choice '{input_name}' mismatch. Expected {expected_choices[input_name]}, found {actual}",
        )

    require("aospa-shadedark" in sources, "config/sources.json must define aospa-shadedark for build-aospa.yml")
    require("build-aosp.yml" not in re.sub(r"(?m)^\s*#.*$", "", workflow), "build-aospa.yml must run standalone and not call build-aosp.yml")
    require("build-advanced.yml" not in re.sub(r"(?m)^\s*#.*$", "", workflow), "build-aospa.yml must run standalone and not call build-advanced.yml")
    require(re.search(r"(?m)^      KERNEL_SOURCE:\s*aospa-shadedark\s*$", workflow) is not None, "build-aospa.yml must build with KERNEL_SOURCE: aospa-shadedark")
    require(re.search(r"""(?m)^      USE_UNAME_HASH:\s*\$\{\{\s*inputs\.uname_hash\s*\}\}\s*$""", workflow) is not None, "build-aospa.yml must wire USE_UNAME_HASH from inputs.uname_hash")
    require(re.search(r"""(?m)^      USE_UNAME_RUN_ID:\s*['"]?auto['"]?\s*$""", workflow) is not None, "build-aospa.yml must set USE_UNAME_RUN_ID: auto")
    require(re.search(r"""(?m)^      USE_UNAME_STYLE:\s*['"]?aospa['"]?\s*$""", workflow) is not None, "build-aospa.yml must lock USE_UNAME_STYLE: aospa")
    require(re.search(r"""(?m)^      USE_UNAME_STYLE:\s*['"]?default['"]?\s*$""", aosp_workflow) is not None, "build-aosp.yml must lock USE_UNAME_STYLE: default")

    # GitHub rejects a workflow_dispatch with more than 25 inputs, and the whole workflow then fails to load.
    aospa_inputs = section_inputs(workflow, "workflow_dispatch", "build-aospa.yml")
    aosp_inputs = section_inputs(aosp_workflow, "workflow_dispatch", "build-aosp.yml")
    require("uname_style" not in aosp_inputs, "build-aosp.yml must not declare AOSPA-only input 'uname_style'")
    require("kernel_source" not in aospa_inputs, "build-aospa.yml is dedicated to aospa-shadedark and must not declare 'kernel_source'")
    for mgr_key in managers:
        if mgr_key == "none":
            continue
        cb_name = f"build_{mgr_key.replace('-', '_')}"
        require(cb_name in aospa_inputs, f"build-aospa.yml must declare manager checkbox '{cb_name}'")
        require(cb_name in aosp_inputs, f"build-aosp.yml must declare manager checkbox '{cb_name}'")
    for label, names in (("build-aospa.yml", aospa_inputs), ("build-aosp.yml", aosp_inputs)):
        require(len(names) <= 25, f"{label} declares {len(names)} workflow_dispatch inputs; GitHub allows at most 25")

    # Build Kernel Custom runs standalone with KERNEL_SOURCE: custom and its own custom_* dispatch inputs.
    custom_workflow = (ROOT / ".github" / "workflows" / "build-custom.yml").read_text(encoding="utf-8")
    require("workflow_dispatch:" in custom_workflow and "jobs:" in custom_workflow, "build-custom.yml must define workflow_dispatch and jobs")
    require("build-aosp.yml" not in re.sub(r"(?m)^\s*#.*$", "", custom_workflow), "build-custom.yml must run standalone and not call build-aosp.yml")
    require("build-advanced.yml" not in re.sub(r"(?m)^\s*#.*$", "", custom_workflow), "build-custom.yml must run standalone and not call build-advanced.yml")
    require(re.search(r"(?m)^\s+KERNEL_SOURCE:\s*custom\s*$", custom_workflow) is not None, "build-custom.yml must build with KERNEL_SOURCE: custom")
    custom_names = ("custom_type", "custom_source", "custom_path")
    for name in custom_names:
        require(name not in aosp_inputs, f"{name} belongs to build-custom.yml, not to the build-aosp.yml dispatch form")
        require(name not in aospa_inputs, f"{name} belongs to build-custom.yml, not to the build-aospa.yml dispatch form")
    custom_inputs = section_inputs(custom_workflow, "workflow_dispatch", "build-custom.yml")
    require(len(custom_inputs) <= 25, f"build-custom.yml declares {len(custom_inputs)} workflow_dispatch inputs; GitHub allows at most 25")
    for name in custom_names:
        require(name in custom_inputs, f"build-custom.yml must declare {name}")
    require(sorted(workflow_choice_options(custom_workflow, "custom_type")) == ["git", "manifest"], "build-custom.yml custom_type must offer exactly manifest and git")
    for input_name in ("device", "toolchain", "lto", "build_scope", "susfs", "nomount"):
        actual = sorted(workflow_choice_options(custom_workflow, input_name))
        require(actual == expected_choices[input_name], f"build-custom.yml choice '{input_name}' mismatch. Expected {expected_choices[input_name]}, found {actual}")

    pzqqt_workflow_path = ROOT / ".github" / "workflows" / "build-pzqqt.yml"
    if pzqqt_workflow_path.is_file():
        pzqqt_workflow = pzqqt_workflow_path.read_text(encoding="utf-8")
        pzqqt_inputs = section_inputs(pzqqt_workflow, "workflow_dispatch", "build-pzqqt.yml")
        require(len(pzqqt_inputs) <= 25, f"build-pzqqt.yml declares {len(pzqqt_inputs)} workflow_dispatch inputs; GitHub allows at most 25")
        pzqqt_variants = sorted(workflow_choice_options(pzqqt_workflow, "variant"))
        require(
            pzqqt_variants == ["bouquet", "melt"],
            f"build-pzqqt.yml choice 'variant' mismatch. Expected ['bouquet', 'melt'], found {pzqqt_variants}",
        )
        pzqqt_susfs = sorted(workflow_choice_options(pzqqt_workflow, "susfs"))
        require(
            pzqqt_susfs == expected_choices["susfs"],
            f"build-pzqqt.yml choice 'susfs' mismatch. Expected {expected_choices['susfs']}, found {pzqqt_susfs}",
        )
        pzqqt_toolchains = sorted(workflow_choice_options(pzqqt_workflow, "toolchain"))
        expected_pzqqt_toolchains = sorted(toolchains.keys())
        require(
            pzqqt_toolchains == expected_pzqqt_toolchains,
            f"build-pzqqt.yml choice 'toolchain' mismatch. Expected {expected_pzqqt_toolchains}, found {pzqqt_toolchains}",
        )
        require("llvm-slim-23.1.7" in toolchains, "config/toolchains.json must define llvm-slim-23.1.7 for build-pzqqt.yml")

    for aux_wf_name in ("check-updates.yml", "cleanup.yml", "auto-build.yml", "auto-retry.yml", "dry-run.yml", "preflight.yml", "reproduce.yml", "update-toolchain.yml", "weekly-digest.yml", "add-manager.yml", "add-source.yml", "add-device.yml", "test-susfs.yml", "compat-matrix.yml", "promote-release.yml"):
        aux_wf_path = ROOT / ".github" / "workflows" / aux_wf_name
        if aux_wf_path.is_file():
            aux_text = aux_wf_path.read_text(encoding="utf-8")
            aux_inputs = section_inputs(aux_text, "workflow_dispatch", aux_wf_name)
            require(len(aux_inputs) <= 25, f"{aux_wf_name} declares {len(aux_inputs)} workflow_dispatch inputs; GitHub allows at most 25")
            if aux_wf_name == "auto-build.yml":
                ab_choices = {**expected_choices, "manager": sorted(key for key in managers if key != "none")}
                for input_name in ("device", "kernel_source", "manager", "susfs", "nomount", "lto"):
                    actual = sorted(workflow_choice_options(aux_text, input_name))
                    require(
                        actual == ab_choices[input_name],
                        f"auto-build.yml choice '{input_name}' mismatch. Expected {ab_choices[input_name]}, found {actual}",
                    )
            elif aux_wf_name == "dry-run.yml":
                dr_choices = {
                    **expected_choices,
                    "kernel_source": sorted(["all", *expected_choices["kernel_source"]]),
                    "manager": sorted(managers.keys()),
                }
                for input_name in ("device", "kernel_source", "manager", "susfs", "nomount", "toolchain", "lto"):
                    actual = sorted(workflow_choice_options(aux_text, input_name))
                    require(
                        actual == dr_choices[input_name],
                        f"dry-run.yml choice '{input_name}' mismatch. Expected {dr_choices[input_name]}, found {actual}",
                    )
            elif aux_wf_name == "preflight.yml":
                for input_name in ("device", "kernel_source", "susfs"):
                    actual = sorted(workflow_choice_options(aux_text, input_name))
                    require(
                        actual == expected_choices[input_name],
                        f"preflight.yml choice '{input_name}' mismatch. Expected {expected_choices[input_name]}, found {actual}",
                    )
            elif aux_wf_name == "add-device.yml":
                dev_tpls = read_json(ROOT / "config" / "device-templates.json")
                require(bool(dev_tpls), "config/device-templates.json must define at least one device template")
                actual_tpls = sorted(workflow_choice_options(aux_text, "template"))
                expected_tpls = sorted(dev_tpls.keys())
                require(
                    actual_tpls == expected_tpls,
                    f"add-device.yml choice 'template' mismatch. Expected {expected_tpls}, found {actual_tpls}",
                )
            elif aux_wf_name == "update-toolchain.yml":
                actual_tc = sorted(workflow_choice_options(aux_text, "toolchain"))
                expected_tc = sorted(toolchains.keys())
                require(
                    actual_tc == expected_tc,
                    f"update-toolchain.yml choice 'toolchain' mismatch. Expected {expected_tc}, found {actual_tc}",
                )
            if aux_wf_name in ("check-updates.yml", "cleanup.yml", "auto-build.yml", "auto-retry.yml", "dry-run.yml", "preflight.yml", "reproduce.yml", "update-toolchain.yml", "weekly-digest.yml", "add-manager.yml", "add-source.yml", "add-device.yml", "test-susfs.yml", "compat-matrix.yml", "promote-release.yml"):
                jobs_match = re.search(r"(?ms)^jobs:\n(.*)$", aux_text)
                require(jobs_match is not None, f"{aux_wf_name} must define a jobs: section")
                jobs_no_comments = "\n".join(line for line in jobs_match.group(1).splitlines() if not line.lstrip().startswith("#"))
                used = set(re.findall(r"\binputs\.([A-Za-z_][A-Za-z0-9_]*)", jobs_no_comments))
                missing = sorted(used - set(aux_inputs))
                require(not missing, f"{aux_wf_name} references inputs it does not declare: {missing}")
                dead = sorted(set(aux_inputs) - used)
                require(not dead, f"{aux_wf_name} declares inputs that are never used in jobs: {dead}")
    # Every standalone build workflow must wire all declared dispatch inputs in jobs: and reference no undeclared input.
    standalone_checks = [
        ("build-aospa.yml", workflow, aospa_inputs),
        ("build-aosp.yml", aosp_workflow, aosp_inputs),
        ("build-custom.yml", custom_workflow, custom_inputs),
    ]
    if pzqqt_workflow_path.is_file():
        standalone_checks.append(("build-pzqqt.yml", pzqqt_workflow, pzqqt_inputs))
    for wf_label, wf_text, wf_inputs in standalone_checks:
        jobs_match = re.search(r"(?ms)^jobs:\n(.*)$", wf_text)
        require(jobs_match is not None, f"{wf_label} must define a jobs: section")
        jobs_no_comments = "\n".join(line for line in jobs_match.group(1).splitlines() if not line.lstrip().startswith("#"))
        used = set(re.findall(r"\binputs\.([A-Za-z_][A-Za-z0-9_]*)", jobs_no_comments))
        missing = sorted(used - set(wf_inputs))
        require(not missing, f"{wf_label} references inputs it does not declare: {missing}")
        dead = sorted(set(wf_inputs) - used)
        require(not dead, f"{wf_label} declares inputs that are never used in jobs: {dead}")

    required_inputs = {
        "kernel_name", "source_ref",
        "manager_ref", "susfs", "nomount", "droidspaces", "extra_kconfig",
        "lto", "build_scope", "ccache", "uname_hash", "uname_run_id", "build_boot_img", "draft_release",
    }
    for input_name in sorted(required_inputs):
        workflow_choice_options(aosp_workflow, input_name)

    anykernel_common = ROOT / "ak3" / "common.sh"
    require(anykernel_common.is_file(), "Missing ak3/common.sh shared AnyKernel helper")

    anykernel = (ROOT / "ak3" / "anykernel.sh").read_text(encoding="utf-8")
    for placeholder in ("__KERNEL_STRING__", "__DEVICE_NAME_1__", "__DEVICE_NAME_2__"):
        require(anykernel.count(placeholder) == 1, f"AnyKernel template must contain exactly one {placeholder}")
    require("# @include common.sh" in anykernel, "ak3/anykernel.sh must include common.sh")

    # Actions outside the "actions/" organisation run with sudo on the runner, so they must not float.
    action_files = [
        *sorted((ROOT / ".github" / "workflows").glob("*.yml")),
        *sorted((ROOT / ".github" / "actions").glob("*/action.yml")),
    ]
    for workflow_file in action_files:
        for match in re.finditer(r"(?m)^\s*(?:-\s*)?uses:\s*([^\s#]+)", workflow_file.read_text(encoding="utf-8")):
            reference = match.group(1)
            if reference.startswith(("actions/", "./")):
                continue
            require(
                re.fullmatch(r".+@[0-9a-f]{40}", reference) is not None,
                f"{workflow_file.relative_to(ROOT)}: pin {reference} to a full commit SHA instead of a branch or tag",
            )

    patch_template = (ROOT / "ak3" / "anykernel-patch.sh").read_text(encoding="utf-8")
    for placeholder in ("__KERNEL_STRING__", "__DEVICE_NAME_1__", "__DEVICE_NAME_2__"):
        require(patch_template.count(placeholder) == 1, f"Patch-menu AnyKernel template must contain exactly one {placeholder}")
    require("# @include common.sh" in patch_template, "ak3/anykernel-patch.sh must include common.sh")
    for tool in ("hpatchz", "keycheck"):
        require((ROOT / "ak3" / "tools-extra" / tool).is_file(), f"Missing ak3/tools-extra/{tool}")
    require((ROOT / "ak3" / "extras" / "ntsync.sh").is_file(), "Missing ak3/extras/ntsync.sh")
    require((ROOT / "ak3" / "extras" / "kb-check.sh").is_file(), "Missing ak3/extras/kb-check.sh")

    for script in (
        "scripts/plan.py",
        "scripts/gh_http.py",
        "scripts/notify_telegram.sh",
        "scripts/weekly_digest.py",
        "scripts/build.sh",
        "scripts/pzqqt_ci.sh",
        "scripts/create_auto_pr.sh",
        "scripts/lib/common.sh",
        "scripts/lib/fetch.sh",
        "scripts/lib/patches.sh",
        "scripts/lib/compile.sh",
        "scripts/lib/package.sh",
        "scripts/lib/menu.sh",
        "scripts/lib/telegram.sh",
        "scripts/build_melt.sh",
        "scripts/prepare_marble_melt.py",
        "scripts/check_susfs_updates.py",
        "scripts/proof_susfs_pr.py",
        "scripts/susfs_sandbox.py",
        "scripts/check_nomount_and_managers.py",
        "scripts/check_upstream_updates.py",
        "scripts/check_patch_conflicts.py",
        "scripts/preflight_check.py",
        "scripts/check_kmi_symvers.py",
        "scripts/check_autobuild.py",
        "scripts/auto_retry_run.py",
        "scripts/diff_release_audit.py",
        "scripts/prune_releases.py",
        "scripts/dispatch_reproduce.py",
        "scripts/bump_toolchain.py",
        "scripts/manage_root_manager.py",
        "scripts/manage_kernel_source.py",
        "scripts/manage_device.py",
        "scripts/make_boot_img.py",
        "scripts/generate_ota_json.py",
        "scripts/apply_susfs_compat.py",
        "scripts/susfs_autofix.py",
        "scripts/autofix_build.py",
        "scripts/apply_droidspaces.py",
        "scripts/apply_extra_kconfig.py",
        "scripts/apply_optional_patches.py",
        "scripts/apply_ntsync.py",
        "scripts/apply_custom_patches.py",
        "scripts/apply_kcfi_full_lto.py",
        "scripts/audit_kernel.py",
        "scripts/quality_gate.py",
        "scripts/extract_build_error.py",
        "scripts/record_build_stats.py",
        "scripts/validate.py",
        "scripts/safe_extract.py",
        "scripts/write_metadata.py",
        "scripts/summarize_dry_run.py",
        "scripts/generate_release_notes.py",
        "scripts/redact_plan.py",
        "scripts/render_ak3.py",
        "scripts/verify_ak3_zip.py",
        "scripts/aospa_lkm.sh",
        "scripts/lkm_repack_nomount.py",
        "scripts/lkm_release.py",
        "scripts/notify_lkm_telegram.sh",
        "scripts/promote_release.sh",
    ):
        require((ROOT / script).is_file(), f"Missing required script: {script}")
    require((ROOT / "patches" / "optional" / "ntsync.patch").is_file(), "Missing optional ntsync patch: patches/optional/ntsync.patch")
    optional_registry = ROOT / "config" / "optional-patches.json"
    require(optional_registry.is_file(), "Missing optional patch registry: config/optional-patches.json")
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import apply_optional_patches
        apply_optional_patches.load_optional_patches(optional_registry, root=ROOT, check_files=True)
    except Exception as exc:
        raise ValidationError(f"Invalid config/optional-patches.json: {exc}") from exc
    build_script = (ROOT / "scripts" / "build.sh").read_text(encoding="utf-8")
    require("trap redact_plan_artifact EXIT" in build_script, "build.sh must redact plan.env on every exit")

    presets_path = ROOT / "config" / "presets.json"
    presets_doc = read_json(presets_path)
    preset_list = presets_doc.get("presets")
    require(isinstance(preset_list, list) and bool(preset_list), "config/presets.json must define a non-empty 'presets' array")
    allowed_preset_wfs = ("build-aospa.yml", "build-aosp.yml", "build-pzqqt.yml")
    wf_texts = {wf: (ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8") for wf in allowed_preset_wfs}
    wf_input_sets = {wf: set(section_inputs(txt, "workflow_dispatch", wf)) for wf, txt in wf_texts.items()}
    seen_preset_ids: set[str] = set()
    for idx, entry in enumerate(preset_list):
        require(isinstance(entry, dict), f"config/presets.json presets[{idx}] must be an object")
        pid = entry.get("id")
        require(
            isinstance(pid, str) and bool(re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,23}", pid)),
            f"config/presets.json presets[{idx}] has invalid id: {pid!r}",
        )
        require(pid not in seen_preset_ids, f"config/presets.json has duplicate preset id '{pid}'")
        seen_preset_ids.add(pid)
        for field in ("label", "summary"):
            val = entry.get(field)
            require(isinstance(val, str) and bool(val.strip()), f"config/presets.json preset '{pid}' missing '{field}'")
        wf = entry.get("workflow")
        require(wf in wf_input_sets, f"config/presets.json preset '{pid}' references unsupported workflow '{wf}'")
        inputs = entry.get("inputs")
        require(isinstance(inputs, dict) and bool(inputs), f"config/presets.json preset '{pid}' must define non-empty 'inputs'")
        unknown_inputs = sorted(set(inputs.keys()) - wf_input_sets[wf])
        require(not unknown_inputs, f"config/presets.json preset '{pid}' has undeclared inputs for {wf}: {unknown_inputs}")
        for k, v in inputs.items():
            require(isinstance(v, str), f"config/presets.json preset '{pid}' input '{k}' must be a string")
            choices = workflow_choice_options(wf_texts[wf], k)
            if choices:
                require(v in choices, f"config/presets.json preset '{pid}' input '{k}'={v!r} not in {choices}")

    lkm_cfg = read_json(ROOT / "config" / "aospa-lkm.json")
    lkm_branches = lkm_cfg.get("branches")
    lkm_variants = lkm_cfg.get("variants")
    require(isinstance(lkm_branches, list) and bool(lkm_branches), "config/aospa-lkm.json must define non-empty 'branches'")
    require(lkm_cfg.get("default_branch") in lkm_branches, "config/aospa-lkm.json default_branch must be in branches")
    require(isinstance(lkm_variants, dict) and bool(lkm_variants), "config/aospa-lkm.json must define non-empty 'variants'")
    require(lkm_cfg.get("default_variant") in lkm_variants, "config/aospa-lkm.json default_variant must be in variants")
    for vname, vobj in lkm_variants.items():
        require(isinstance(vobj, dict), f"config/aospa-lkm.json variant '{vname}' must be an object")
        require(isinstance(vobj.get("repo"), str) and "/" in vobj["repo"], f"config/aospa-lkm.json variant '{vname}' needs owner/repo")
        require(isinstance(vobj.get("branch"), str) and bool(vobj["branch"].strip()), f"config/aospa-lkm.json variant '{vname}' needs branch")
    for lkm_asset in ("lkm/manifest.xml", "lkm/build.sh", "lkm/setlocalversion"):
        require((ROOT / lkm_asset).is_file(), f"Missing required AOSPA LKM asset: {lkm_asset}")
    lkm_wf_path = ROOT / ".github" / "workflows" / "build-aospa-lkm.yml"
    require(lkm_wf_path.is_file(), "Missing .github/workflows/build-aospa-lkm.yml")
    lkm_wf = lkm_wf_path.read_text(encoding="utf-8")
    require("workflow_call:" not in re.sub(r"(?m)^\s*#.*$", "", lkm_wf), "build-aospa-lkm.yml must not declare workflow_call")
    lkm_inputs = section_inputs(lkm_wf, "workflow_dispatch", "build-aospa-lkm.yml")
    require(len(lkm_inputs) <= 25, f"build-aospa-lkm.yml has {len(lkm_inputs)} workflow_dispatch inputs; GitHub allows at most 25")
    require(
        workflow_choice_options(lkm_wf, "source_branch") == lkm_branches,
        "build-aospa-lkm.yml source_branch choices must match config/aospa-lkm.json branches",
    )
    expected_lkm_variants = [*lkm_variants.keys(), "NoMount-only", "All"]
    require(
        workflow_choice_options(lkm_wf, "ksu_variant") == expected_lkm_variants,
        f"build-aospa-lkm.yml ksu_variant choices must match {expected_lkm_variants}",
    )
    lkm_jobs_section = lkm_wf.split("\njobs:\n", 1)[1]
    for inp in lkm_inputs:
        require(f"inputs.{inp}" in lkm_jobs_section, f"build-aospa-lkm.yml input '{inp}' is not wired in jobs")

    # Cross-check Telegram bot workflow name registries against actual .github/workflows/*.yml names.
    actual_wf_names: set[str] = set()
    for wf_file in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        m_name = re.search(r"^name:\s*(.+?)\s*$", wf_file.read_text(encoding="utf-8"), re.M)
        if m_name:
            actual_wf_names.add(m_name.group(1).strip("'\""))
    bot_worker_text = (ROOT / "bot" / "worker.js").read_text(encoding="utf-8")
    for const_name in ("BUILD_WORKFLOW_NAMES", "HEALTH_WORKFLOW_NAMES", "STATS_WORKFLOW_NAMES"):
        m_const = re.search(rf"const\s+{const_name}\s*=[\s\S]*?;", bot_worker_text)
        require(m_const is not None, f"bot/worker.js is missing {const_name}")
        assert m_const is not None
        entries = re.findall(r'"([^"]+)"', m_const.group(0))
        require(bool(entries), f"bot/worker.js {const_name} must not be empty")
        for wf_label in entries:
            require(
                wf_label in actual_wf_names,
                f"bot/worker.js {const_name} references unknown workflow name '{wf_label}' (known: {sorted(actual_wf_names)})",
            )

    # Cross-check auto-retry.yml workflow_run.workflows against actual .github/workflows/*.yml names.
    auto_retry_wf = ROOT / ".github" / "workflows" / "auto-retry.yml"
    if auto_retry_wf.is_file():
        ar_text = auto_retry_wf.read_text(encoding="utf-8")
        m_ar = re.search(r"(?ms)^  workflow_run:\n    workflows:\n(.*?)(?=^    \S|^  \S|\Z)", ar_text)
        require(m_ar is not None, "auto-retry.yml must declare workflow_run.workflows")
        assert m_ar is not None
        ar_wfs = [m.strip("'\"") for m in re.findall(r"(?m)^      -\s+(.+?)\s*$", m_ar.group(1))]
        require(bool(ar_wfs), "auto-retry.yml workflow_run.workflows must not be empty")
        for wf_label in ar_wfs:
            require(
                wf_label in actual_wf_names,
                f"auto-retry.yml workflow_run references unknown workflow name '{wf_label}' (known: {sorted(actual_wf_names)})",
            )

    return [
        f"Validated {len(sources)} kernel sources, {len(managers)} managers, {len(toolchains)} toolchains, and {len(devices)} device(s).",
        "Workflow dropdown choices match the configuration files (build-aospa.yml, build-aosp.yml and build-custom.yml).",
        "build-aospa.yml, build-aosp.yml, and build-custom.yml all run standalone with every declared input wired in jobs.",
        "Source, manager, toolchain, device, and AnyKernel template checks passed.",
    ]


def main() -> None:
    try:
        messages = validate()
    except ValidationError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    for message in messages:
        print(f"OK: {message}")


if __name__ == "__main__":
    main()
