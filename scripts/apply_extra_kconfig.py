#!/usr/bin/env python3
"""Validate, apply, and verify optional extra_kconfig presets and CONFIG_* overrides.

Accepts comma-, space-, or newline-separated tokens consisting of:
  - Curated preset names: bbr, westwood, ntfs3, exfat, erofs, lz4, zstd, wireguard
  - Explicit assignments: CONFIG_FOO=y|n|m|<int>|0x<hex>|"<str>"

All directives are strictly whitelisted and applied exclusively via the kernel
tree's scripts/config utility using argv lists (never shell evaluation).
After ``make olddefconfig``, ``--verify`` checks which overrides survived Kconfig
dependency resolution and optionally writes a concise status file for summaries.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
DEFAULT_PRESETS_JSON = ROOT / "config" / "kconfig-presets.json"

DIRECTIVE_RE = re.compile(
    r'^CONFIG_([A-Z][A-Z0-9_]{0,127})=(y|n|m|[0-9]+|0x[0-9a-fA-F]+|"[^"\\$`\r\n]*")$'
)
PRESET_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_DIRECTIVES = 96


class ExtraKconfigError(ValueError):
    """Raised when extra_kconfig contains invalid or unsafe syntax."""


def load_presets(presets_file: Path = DEFAULT_PRESETS_JSON) -> dict[str, tuple[tuple[str, str], ...]]:
    """Load, validate, and expand curated extra_kconfig presets and bundles from a JSON file."""
    try:
        raw = json.loads(presets_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ExtraKconfigError(f"Unable to read kconfig presets from {presets_file}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ExtraKconfigError(f"kconfig presets file {presets_file} must contain a JSON object")

    direct_options: dict[str, list[tuple[str, str]]] = {}
    includes_map: dict[str, list[str]] = {}
    for name, entry in raw.items():
        if not isinstance(name, str) or not PRESET_NAME_RE.fullmatch(name):
            raise ExtraKconfigError(f"Invalid preset name {name!r} in {presets_file}")
        if not isinstance(entry, dict):
            raise ExtraKconfigError(f"Preset {name!r} in {presets_file} must be a JSON object")

        raw_opts = entry.get("options")
        raw_inc = entry.get("includes")
        if raw_opts is None and raw_inc is None:
            raise ExtraKconfigError(
                f"Preset {name!r} in {presets_file} must define a non-empty 'options' object or 'includes' list"
            )

        pairs: list[tuple[str, str]] = []
        if raw_opts is not None:
            if not isinstance(raw_opts, dict):
                raise ExtraKconfigError(f"Preset {name!r} 'options' in {presets_file} must be a JSON object")
            for sym, val in raw_opts.items():
                if not isinstance(sym, str) or not isinstance(val, str):
                    raise ExtraKconfigError(f"Preset {name!r} option {sym!r} must map string symbol to string value")
                clean_sym = sym[7:] if sym.startswith("CONFIG_") else sym
                if not DIRECTIVE_RE.fullmatch(f"CONFIG_{clean_sym}={val}"):
                    raise ExtraKconfigError(
                        f"Preset {name!r} contains invalid Kconfig directive CONFIG_{clean_sym}={val}"
                    )
                pairs.append((clean_sym, val))

        inc_list: list[str] = []
        if raw_inc is not None:
            if not isinstance(raw_inc, list) or not raw_inc or any(not isinstance(item, str) for item in raw_inc):
                raise ExtraKconfigError(
                    f"Preset {name!r} 'includes' in {presets_file} must be a non-empty list of preset names"
                )
            inc_list = [item.strip().lower() for item in raw_inc]

        if not pairs and not inc_list:
            raise ExtraKconfigError(
                f"Preset {name!r} in {presets_file} must define at least one option or included preset"
            )
        direct_options[name] = pairs
        includes_map[name] = inc_list

    resolved: dict[str, tuple[tuple[str, str], ...]] = {}

    def _expand(name: str, stack: list[str]) -> tuple[tuple[str, str], ...]:
        if name in resolved:
            return resolved[name]
        if name in stack:
            cycle = " -> ".join([*stack, name])
            raise ExtraKconfigError(f"Circular preset include detected in {presets_file}: {cycle}")
        if name not in direct_options:
            raise ExtraKconfigError(f"Unknown included preset {name!r} referenced in {presets_file}")

        merged: dict[str, str] = {}
        next_stack = [*stack, name]
        for dep in includes_map[name]:
            if dep not in direct_options:
                raise ExtraKconfigError(
                    f"Preset {name!r} in {presets_file} includes unknown preset {dep!r}"
                )
            for sym, val in _expand(dep, next_stack):
                merged[sym] = val
        for sym, val in direct_options[name]:
            merged[sym] = val
        resolved[name] = tuple(merged.items())
        return resolved[name]

    for name in raw:
        _expand(name, [])
    return resolved


PRESETS: dict[str, tuple[tuple[str, str], ...]] = load_presets()


def tokenize_spec(raw: str) -> list[str]:
    text = (raw or "").strip()
    if not text:
        return []
    if any(ord(ch) < 32 and ch not in "\t\n\r" for ch in text):
        raise ExtraKconfigError("extra_kconfig contains disallowed control characters")
    if text.count('"') % 2 != 0:
        raise ExtraKconfigError("extra_kconfig contains an unmatched double quote")

    tokens: list[str] = []
    buf: list[str] = []
    in_quotes = False
    for ch in text:
        if ch == '"':
            in_quotes = not in_quotes
            buf.append(ch)
        elif not in_quotes and ch in ", \t\r\n":
            if buf:
                tokens.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
    if buf:
        tokens.append("".join(buf))
    return tokens


def parse_extra_kconfig(
    raw: str,
    *,
    presets_file: Path | None = None,
) -> list[tuple[str, str]]:
    """Expand presets and validate all CONFIG_* overrides into (SYMBOL, VALUE) pairs."""
    tokens = tokenize_spec(raw)
    if not tokens:
        return []

    presets = load_presets(presets_file) if presets_file is not None else PRESETS
    ordered: dict[str, str] = {}
    for token in tokens:
        lower = token.lower()
        if lower in presets:
            for sym, val in presets[lower]:
                ordered[sym] = val
            continue
        match = DIRECTIVE_RE.fullmatch(token)
        if not match:
            allowed_presets = ", ".join(sorted(presets))
            raise ExtraKconfigError(
                f"Invalid extra_kconfig token {token!r}; use a preset ({allowed_presets}) "
                'or CONFIG_NAME=y|n|m|<int>|"<str>"'
            )
        ordered[match.group(1)] = match.group(2)

    if len(ordered) > MAX_DIRECTIVES:
        raise ExtraKconfigError(f"Too many extra_kconfig entries ({len(ordered)} > {MAX_DIRECTIVES})")
    return list(ordered.items())


def normalize_spec(raw: str, *, presets_file: Path | None = None) -> str:
    tokens = tokenize_spec(raw)
    # Validate first so invalid tokens are rejected before returning normalized display text.
    parse_extra_kconfig(raw, presets_file=presets_file)
    return " ".join(tokens)


def build_config_args(directives: list[tuple[str, str]]) -> list[str]:
    args: list[str] = []
    for symbol, value in directives:
        if value == "y":
            args.extend(["-e", symbol])
        elif value == "n":
            args.extend(["-d", symbol])
        elif value == "m":
            args.extend(["-m", symbol])
        elif value.startswith('"') and value.endswith('"'):
            args.extend(["--set-str", symbol, value[1:-1]])
        else:
            args.extend(["--set-val", symbol, value])
    return args


def apply_extra_kconfig(
    kernel_dir: Path,
    config_file: Path,
    raw_spec: str,
    *,
    presets_file: Path | None = None,
) -> list[tuple[str, str]]:
    directives = parse_extra_kconfig(raw_spec, presets_file=presets_file)
    if not directives:
        return []

    scripts_config = kernel_dir / "scripts" / "config"
    if not scripts_config.is_file():
        raise ExtraKconfigError(f"Kernel scripts/config not found: {scripts_config}")
    if not config_file.is_file():
        raise ExtraKconfigError(f"Kernel config file not found: {config_file}")

    import apply_optional_patches

    try:
        patch_outcomes = apply_optional_patches.apply_requested_optional_patches(kernel_dir, directives)
    except apply_optional_patches.OptionalPatchError as exc:
        raise ExtraKconfigError(f"Failed to prepare optional driver patch: {exc}") from exc
    for patch_key, patch_status in patch_outcomes:
        if patch_key == "ntsync":
            print(f"NTSYNC driver patch: {patch_status}")
        else:
            print(f"Optional patch {patch_key}: {patch_status}")

    cmd = [str(scripts_config), "--file", str(config_file), *build_config_args(directives)]
    proc = subprocess.run(cmd, cwd=kernel_dir, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise ExtraKconfigError(f"scripts/config failed: {detail}")
    return directives


CONFIG_SET_RE = re.compile(r"^CONFIG_([A-Z][A-Z0-9_]*)=(.*)$")
CONFIG_UNSET_RE = re.compile(r"^#\s+CONFIG_([A-Z][A-Z0-9_]*)\s+is not set\s*$")


def parse_kconfig_file(config_file: Path) -> dict[str, str]:
    """Parse a Linux .config file into a {SYMBOL: value} mapping ('n' for unset)."""
    if not config_file.is_file():
        raise ExtraKconfigError(f"Kernel config file not found: {config_file}")
    values: dict[str, str] = {}
    for raw in config_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        m_set = CONFIG_SET_RE.match(line)
        if m_set:
            values[m_set.group(1)] = m_set.group(2)
            continue
        m_unset = CONFIG_UNSET_RE.match(line)
        if m_unset:
            values[m_unset.group(1)] = "n"
    return values


def verify_extra_kconfig(
    config_file: Path,
    raw_spec: str,
    *,
    presets_file: Path | None = None,
) -> dict[str, list[tuple[str, str, str]]]:
    """Check which requested extra_kconfig overrides survived olddefconfig.

    Returns ``{"kept": [(sym, wanted, actual), ...], "dropped": [(sym, wanted, actual), ...]}``.
    """
    directives = parse_extra_kconfig(raw_spec, presets_file=presets_file)
    if not directives:
        return {"kept": [], "dropped": []}

    parsed = parse_kconfig_file(config_file)
    kept: list[tuple[str, str, str]] = []
    dropped: list[tuple[str, str, str]] = []
    for sym, wanted in directives:
        actual = parsed.get(sym, "not set")
        if wanted == "n":
            if actual in {"n", "not set"}:
                kept.append((sym, wanted, actual))
            else:
                dropped.append((sym, wanted, actual))
        else:
            if actual == wanted:
                kept.append((sym, wanted, actual))
            else:
                dropped.append((sym, wanted, actual))
    return {"kept": kept, "dropped": dropped}


def format_verification_status(result: dict[str, list[tuple[str, str, str]]]) -> str:
    kept = result["kept"]
    dropped = result["dropped"]
    total = len(kept) + len(dropped)
    if total == 0:
        return ""
    if not dropped:
        return f"{len(kept)}/{total} kept"
    dropped_names = ", ".join(f"CONFIG_{sym}" for sym, _, _ in dropped[:6])
    if len(dropped) > 6:
        dropped_names += f", +{len(dropped) - 6} more"
    return f"{len(kept)}/{total} kept (dropped: {dropped_names})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", default="", help="Comma/space-separated presets or CONFIG_*=value items")
    parser.add_argument("--validate-only", action="store_true", help="Validate --spec and print normalized string")
    parser.add_argument("--verify", action="store_true", help="Verify --spec against --config-file after olddefconfig")
    parser.add_argument("--record", type=Path, default=None, help="Optional file path to write verification summary")
    parser.add_argument("--kernel-dir", type=Path, default=None, help="Path to kernel source root")
    parser.add_argument("--config-file", type=Path, default=None, help="Path to target .config or defconfig")
    parser.add_argument("--presets-file", type=Path, default=None, help="Optional path to kconfig-presets.json")
    parser.add_argument("--list-presets", action="store_true", help="List available preset names and exit")
    args = parser.parse_args(argv)

    try:
        if args.list_presets:
            presets = load_presets(args.presets_file) if args.presets_file is not None else PRESETS
            for name in sorted(presets):
                print(name)
            return 0
        if args.validate_only:
            print(normalize_spec(args.spec, presets_file=args.presets_file))
            return 0
        if args.verify:
            if args.config_file is None:
                parser.error("--config-file is required when --verify is set")
            result = verify_extra_kconfig(args.config_file, args.spec, presets_file=args.presets_file)
            status = format_verification_status(result)
            if args.record is not None and status:
                args.record.parent.mkdir(parents=True, exist_ok=True)
                args.record.write_text(status + "\n", encoding="utf-8")
            for sym, wanted, actual in result["dropped"]:
                print(
                    f"::warning::extra_kconfig override CONFIG_{sym}={wanted} did not survive olddefconfig (actual: {actual})",
                    file=sys.stderr,
                )
            if status:
                print(f"Verified extra_kconfig after olddefconfig: {status}")
            return 0
        if args.kernel_dir is None or args.config_file is None:
            parser.error("--kernel-dir and --config-file are required unless --validate-only or --verify is set")
        applied = apply_extra_kconfig(
            args.kernel_dir,
            args.config_file,
            args.spec,
            presets_file=args.presets_file,
        )
    except ExtraKconfigError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    if applied:
        summary = ", ".join(f"CONFIG_{sym}={val}" for sym, val in applied)
        print(f"Applied {len(applied)} extra Kconfig override(s): {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
