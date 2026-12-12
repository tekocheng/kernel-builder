#!/usr/bin/env python3
"""Config-driven registry and applier for opt-in feature patches under patches/optional/.

Reads ``config/optional-patches.json`` so new optional backport patches can be added
declaratively without hardcoding Kconfig symbol checks into ``apply_extra_kconfig.py``.
Each entry specifies:
  - ``description``: human-readable summary
  - ``triggers``: list of Kconfig symbols (without CONFIG_ prefix) that activate the patch when set to y or m
  - ``patch``: relative path under ``patches/optional/``
  - ``detect_files`` (optional): relative kernel tree paths; if all exist, the patch is treated as already present
  - ``handler`` (optional): named built-in handler (e.g. ``ntsync``) for complex tree wiring
  - ``kconfig_wire`` / ``makefile_wire`` (optional): declarative Kconfig/Makefile wiring for pure-config entries
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

DEFAULT_REGISTRY_JSON = ROOT / "config" / "optional-patches.json"
PATCH_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$")
ALLOWED_ENTRY_FIELDS = frozenset(
    {
        "description",
        "triggers",
        "patch",
        "detect_files",
        "handler",
        "kconfig_wire",
        "makefile_wire",
        "notes",
    }
)
KNOWN_HANDLERS = frozenset({"ntsync"})


class OptionalPatchError(RuntimeError):
    """Raised when an optional patch registry entry or patch application fails."""


def _is_safe_relpath(raw: str) -> bool:
    if not isinstance(raw, str) or not raw.strip():
        return False
    if raw.startswith(("/", "\\")) or "\\" in raw or "\x00" in raw:
        return False
    parts = Path(raw).parts
    return bool(parts) and ".." not in parts


def validate_registry_data(raw: Any, *, root: Path = ROOT, check_files: bool = True) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, dict):
        raise OptionalPatchError("optional-patches registry must be a JSON object")

    validated: dict[str, dict[str, Any]] = {}
    for key, entry in raw.items():
        if not isinstance(key, str) or not PATCH_KEY_RE.fullmatch(key):
            raise OptionalPatchError(f"Invalid optional patch key {key!r}")
        if not isinstance(entry, dict):
            raise OptionalPatchError(f"Optional patch {key!r} must be a JSON object")
        unknown = sorted(set(entry) - ALLOWED_ENTRY_FIELDS)
        if unknown:
            raise OptionalPatchError(
                f"Optional patch {key!r} has unknown fields {unknown}; allowed: {sorted(ALLOWED_ENTRY_FIELDS)}"
            )
        desc = entry.get("description")
        if not isinstance(desc, str) or not desc.strip():
            raise OptionalPatchError(f"Optional patch {key!r} requires a non-empty 'description'")

        triggers = entry.get("triggers")
        if not isinstance(triggers, list) or not triggers:
            raise OptionalPatchError(f"Optional patch {key!r} requires a non-empty 'triggers' list")
        clean_triggers: list[str] = []
        for sym in triggers:
            if not isinstance(sym, str):
                raise OptionalPatchError(f"Optional patch {key!r} trigger must be a string")
            clean = sym[7:] if sym.startswith("CONFIG_") else sym
            if not SYMBOL_RE.fullmatch(clean):
                raise OptionalPatchError(f"Optional patch {key!r} has invalid trigger symbol {sym!r}")
            clean_triggers.append(clean)

        patch_rel = entry.get("patch")
        if not _is_safe_relpath(patch_rel) or not str(patch_rel).startswith("patches/optional/"):
            raise OptionalPatchError(
                f"Optional patch {key!r} 'patch' must be a relative path under patches/optional/, got {patch_rel!r}"
            )
        if check_files and not (root / str(patch_rel)).is_file():
            raise OptionalPatchError(f"Optional patch {key!r} file not found: {patch_rel}")

        detect_files = entry.get("detect_files", [])
        if not isinstance(detect_files, list) or any(not _is_safe_relpath(p) for p in detect_files):
            raise OptionalPatchError(f"Optional patch {key!r} 'detect_files' must be a list of safe relative paths")

        handler = entry.get("handler", "")
        if handler:
            if not isinstance(handler, str) or handler not in KNOWN_HANDLERS:
                raise OptionalPatchError(
                    f"Optional patch {key!r} has unknown handler {handler!r}; known: {sorted(KNOWN_HANDLERS)}"
                )

        for wire_key, req_fields in (
            ("kconfig_wire", ("file", "marker", "snippet")),
            ("makefile_wire", ("file", "marker", "line")),
        ):
            if wire_key in entry:
                wire = entry[wire_key]
                if not isinstance(wire, dict):
                    raise OptionalPatchError(f"Optional patch {key!r} {wire_key} must be an object")
                for rf in req_fields:
                    if not isinstance(wire.get(rf), str) or not wire[rf]:
                        raise OptionalPatchError(f"Optional patch {key!r} {wire_key}.{rf} must be a non-empty string")
                if not _is_safe_relpath(wire["file"]):
                    raise OptionalPatchError(f"Optional patch {key!r} {wire_key}.file must be a safe relative path")
                if wire_key == "kconfig_wire" and "anchor" in wire and not isinstance(wire["anchor"], str):
                    raise OptionalPatchError(f"Optional patch {key!r} kconfig_wire.anchor must be a string")

        normalized = dict(entry)
        normalized["triggers"] = clean_triggers
        validated[key] = normalized
    return validated


def load_optional_patches(
    registry_file: Path = DEFAULT_REGISTRY_JSON,
    *,
    root: Path | None = None,
    check_files: bool = True,
) -> dict[str, dict[str, Any]]:
    """Load and validate config/optional-patches.json."""
    try:
        raw = json.loads(registry_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OptionalPatchError(f"Unable to read optional patch registry {registry_file}: {exc}") from exc
    resolved_root = root if root is not None else ROOT
    return validate_registry_data(raw, root=resolved_root, check_files=check_files)


def matching_optional_patches(
    directives: list[tuple[str, str]],
    registry: dict[str, dict[str, Any]],
) -> list[tuple[str, dict[str, Any]]]:
    """Return ordered optional patch entries triggered by enabled (y/m) Kconfig symbols."""
    enabled = {sym for sym, val in directives if val in {"y", "m"}}
    if not enabled:
        return []
    matched: list[tuple[str, dict[str, Any]]] = []
    for key, entry in registry.items():
        if any(trig in enabled for trig in entry.get("triggers", [])):
            matched.append((key, entry))
    return matched


def _apply_unified_patch(kernel_dir: Path, patch_file: Path) -> str:
    """Apply a unified diff idempotently using git apply or patch -p1."""
    if not patch_file.is_file():
        raise OptionalPatchError(f"Missing optional patch file: {patch_file}")

    has_git_bin = shutil.which("git") is not None
    has_git_repo = has_git_bin and (kernel_dir / ".git").exists()
    has_patch = shutil.which("patch") is not None

    if has_git_repo or (has_git_bin and not has_patch):
        git_env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(kernel_dir.resolve().parent)}
        chk = subprocess.run(
            ["git", "apply", "--check", "--whitespace=nowarn", str(patch_file)],
            cwd=kernel_dir,
            env=git_env,
            capture_output=True,
            text=True,
            check=False,
        )
        if chk.returncode == 0:
            res = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", str(patch_file)],
                cwd=kernel_dir,
                env=git_env,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode != 0:
                detail = (res.stderr or res.stdout).strip()
                raise OptionalPatchError(f"git apply failed for {patch_file.name}: {detail}")
            return "applied"

        rev = subprocess.run(
            ["git", "apply", "--reverse", "--check", "--whitespace=nowarn", str(patch_file)],
            cwd=kernel_dir,
            env=git_env,
            capture_output=True,
            text=True,
            check=False,
        )
        if rev.returncode == 0:
            return "already_present"

        if not has_patch:
            detail = (chk.stderr or chk.stdout).strip()
            raise OptionalPatchError(f"git apply --check failed for {patch_file.name}: {detail}")

    if has_patch:
        dry = subprocess.run(
            ["patch", "-p1", "--batch", "--forward", "--dry-run", "-i", str(patch_file)],
            cwd=kernel_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        if dry.returncode == 0:
            res = subprocess.run(
                ["patch", "-p1", "--batch", "--forward", "-i", str(patch_file)],
                cwd=kernel_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode != 0:
                detail = (res.stderr or res.stdout).strip()
                raise OptionalPatchError(f"patch -p1 failed for {patch_file.name}: {detail}")
            return "applied"

        rev = subprocess.run(
            ["patch", "-p1", "--batch", "--reverse", "--dry-run", "-i", str(patch_file)],
            cwd=kernel_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        if rev.returncode == 0:
            return "already_present"
        detail = (dry.stderr or dry.stdout).strip()
        raise OptionalPatchError(f"patch -p1 --dry-run failed for {patch_file.name}: {detail}")

    raise OptionalPatchError("Neither git nor patch is available to apply optional patches")


def _apply_declarative_wiring(kernel_dir: Path, key: str, entry: dict[str, Any]) -> None:
    kw = entry.get("kconfig_wire")
    if isinstance(kw, dict):
        kpath = kernel_dir / kw["file"]
        if not kpath.is_file():
            raise OptionalPatchError(f"Optional patch {key!r}: missing Kconfig file {kw['file']}")
        text = kpath.read_text(encoding="utf-8", errors="replace")
        if kw["marker"] not in text:
            anchor = str(kw.get("anchor", "endmenu") or "")
            snippet = kw["snippet"].rstrip("\n") + "\n"
            matches = list(re.finditer(rf"(?m)^{re.escape(anchor)}\b", text)) if anchor else []
            if matches:
                idx = matches[-1].start()
                updated = text[:idx] + snippet + "\n" + text[idx:]
            else:
                updated = text.rstrip("\n") + "\n\n" + snippet
            kpath.write_text(updated, encoding="utf-8")

    mw = entry.get("makefile_wire")
    if isinstance(mw, dict):
        mpath = kernel_dir / mw["file"]
        if not mpath.is_file():
            raise OptionalPatchError(f"Optional patch {key!r}: missing Makefile {mw['file']}")
        text = mpath.read_text(encoding="utf-8", errors="replace")
        if mw["marker"] not in text:
            line = mw["line"].rstrip("\n") + "\n"
            updated = text.rstrip("\n") + "\n" + line
            mpath.write_text(updated, encoding="utf-8")


def apply_optional_patch(
    kernel_dir: Path,
    key: str,
    entry: dict[str, Any],
    *,
    root: Path = ROOT,
) -> str:
    """Apply a single validated optional patch entry to ``kernel_dir``."""
    patch_file = root / str(entry["patch"])
    handler = str(entry.get("handler") or "")
    if handler == "ntsync":
        import apply_ntsync

        try:
            return apply_ntsync.apply_ntsync(kernel_dir, patch_file=patch_file)
        except apply_ntsync.NtsyncPatchError as exc:
            raise OptionalPatchError(str(exc)) from exc

    detect_files = [kernel_dir / rel for rel in entry.get("detect_files", [])]
    if detect_files and all(p.is_file() for p in detect_files):
        _apply_declarative_wiring(kernel_dir, key, entry)
        return "already_present"

    status = _apply_unified_patch(kernel_dir, patch_file)
    _apply_declarative_wiring(kernel_dir, key, entry)
    return status


def apply_requested_optional_patches(
    kernel_dir: Path,
    directives: list[tuple[str, str]],
    *,
    registry_file: Path = DEFAULT_REGISTRY_JSON,
    root: Path = ROOT,
) -> list[tuple[str, str]]:
    """Apply every optional patch whose trigger symbol is enabled in ``directives``."""
    if not registry_file.is_file():
        return []
    registry = load_optional_patches(registry_file, root=root, check_files=True)
    matched = matching_optional_patches(directives, registry)
    outcomes: list[tuple[str, str]] = []
    for key, entry in matched:
        status = apply_optional_patch(kernel_dir, key, entry, root=root)
        outcomes.append((key, status))
    return outcomes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY_JSON)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--list", action="store_true", help="List configured optional patches and exit")
    parser.add_argument("--kernel-dir", type=Path, default=None, help="Target kernel source root")
    parser.add_argument("--key", action="append", default=[], help="Explicit optional patch key to apply (repeatable)")
    parser.add_argument("--symbol", action="append", default=[], help="Enabled Kconfig symbol to match (repeatable)")
    args = parser.parse_args(argv)

    try:
        registry = load_optional_patches(args.registry, root=args.root, check_files=True)
        if args.list:
            for key, entry in registry.items():
                trigs = ",".join(entry["triggers"])
                print(f"{key}\t{trigs}\t{entry['patch']}\t{entry['description']}")
            return 0
        if args.kernel_dir is None:
            parser.error("--kernel-dir is required unless --list is set")

        selected: list[tuple[str, dict[str, Any]]] = []
        seen: set[str] = set()
        for key in args.key:
            if key not in registry:
                raise OptionalPatchError(f"Unknown optional patch key {key!r}")
            if key not in seen:
                selected.append((key, registry[key]))
                seen.add(key)
        if args.symbol:
            directives = [(s[7:] if s.startswith("CONFIG_") else s, "y") for s in args.symbol]
            for key, entry in matching_optional_patches(directives, registry):
                if key not in seen:
                    selected.append((key, entry))
                    seen.add(key)

        for key, entry in selected:
            status = apply_optional_patch(args.kernel_dir, key, entry, root=args.root)
            print(f"Optional patch {key}: {status}")
    except OptionalPatchError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
