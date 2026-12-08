#!/usr/bin/env python3
"""Validate and apply optional extra_kconfig presets and CONFIG_* overrides.

Accepts comma-, space-, or newline-separated tokens consisting of:
  - Curated preset names: bbr, ntfs3, lz4, zstd
  - Explicit assignments: CONFIG_FOO=y|n|m|<int>|0x<hex>|"<str>"

All directives are strictly whitelisted and applied exclusively via the kernel
tree's scripts/config utility using argv lists (never shell evaluation).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

PRESETS: dict[str, tuple[tuple[str, str], ...]] = {
    "bbr": (
        ("TCP_CONG_ADVANCED", "y"),
        ("TCP_CONG_BBR", "y"),
        ("DEFAULT_BBR", "y"),
        ("DEFAULT_TCP_CONG", '"bbr"'),
        ("NET_SCH_FQ", "y"),
    ),
    "ntfs3": (
        ("NTFS3_FS", "y"),
        ("NTFS3_LZX_XPRESS", "y"),
        ("NTFS3_FS_POSIX_ACL", "y"),
    ),
    "lz4": (
        ("CRYPTO_LZ4", "y"),
        ("ZRAM_DEF_COMP_LZ4", "y"),
    ),
    "zstd": (
        ("CRYPTO_ZSTD", "y"),
        ("ZRAM_DEF_COMP_ZSTD", "y"),
    ),
}

DIRECTIVE_RE = re.compile(
    r'^CONFIG_([A-Z][A-Z0-9_]{0,127})=(y|n|m|[0-9]+|0x[0-9a-fA-F]+|"[^"\\$`\r\n]*")$'
)
TOKEN_SCAN_RE = re.compile(r'(?:[^\s,"]+|"[^"]*")+(?:=(?:[^\s,"]+|"[^"]*"))?')
MAX_DIRECTIVES = 64


class ExtraKconfigError(ValueError):
    """Raised when extra_kconfig contains invalid or unsafe syntax."""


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


def parse_extra_kconfig(raw: str) -> list[tuple[str, str]]:
    """Expand presets and validate all CONFIG_* overrides into (SYMBOL, VALUE) pairs."""
    tokens = tokenize_spec(raw)
    if not tokens:
        return []

    ordered: dict[str, str] = {}
    for token in tokens:
        lower = token.lower()
        if lower in PRESETS:
            for sym, val in PRESETS[lower]:
                ordered[sym] = val
            continue
        match = DIRECTIVE_RE.fullmatch(token)
        if not match:
            allowed_presets = ", ".join(sorted(PRESETS))
            raise ExtraKconfigError(
                f"Invalid extra_kconfig token {token!r}; use a preset ({allowed_presets}) "
                'or CONFIG_NAME=y|n|m|<int>|"<str>"'
            )
        ordered[match.group(1)] = match.group(2)

    if len(ordered) > MAX_DIRECTIVES:
        raise ExtraKconfigError(f"Too many extra_kconfig entries ({len(ordered)} > {MAX_DIRECTIVES})")
    return list(ordered.items())


def normalize_spec(raw: str) -> str:
    tokens = tokenize_spec(raw)
    # Validate first so invalid tokens are rejected before returning normalized display text.
    parse_extra_kconfig(raw)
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


def apply_extra_kconfig(kernel_dir: Path, config_file: Path, raw_spec: str) -> list[tuple[str, str]]:
    directives = parse_extra_kconfig(raw_spec)
    if not directives:
        return []

    scripts_config = kernel_dir / "scripts" / "config"
    if not scripts_config.is_file():
        raise ExtraKconfigError(f"Kernel scripts/config not found: {scripts_config}")
    if not config_file.is_file():
        raise ExtraKconfigError(f"Kernel config file not found: {config_file}")

    cmd = [str(scripts_config), "--file", str(config_file), *build_config_args(directives)]
    proc = subprocess.run(cmd, cwd=kernel_dir, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise ExtraKconfigError(f"scripts/config failed: {detail}")
    return directives


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", default="", help="Comma/space-separated presets or CONFIG_*=value items")
    parser.add_argument("--validate-only", action="store_true", help="Validate --spec and print normalized string")
    parser.add_argument("--kernel-dir", type=Path, default=None, help="Path to kernel source root")
    parser.add_argument("--config-file", type=Path, default=None, help="Path to target .config or defconfig")
    args = parser.parse_args(argv)

    try:
        if args.validate_only:
            print(normalize_spec(args.spec))
            return 0
        if args.kernel_dir is None or args.config_file is None:
            parser.error("--kernel-dir and --config-file are required unless --validate-only is set")
        applied = apply_extra_kconfig(args.kernel_dir, args.config_file, args.spec)
    except ExtraKconfigError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    if applied:
        summary = ", ".join(f"CONFIG_{sym}={val}" for sym, val in applied)
        print(f"Applied {len(applied)} extra Kconfig override(s): {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
