"""Shared helpers for unit tests."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_MODULES: tuple[Path, ...] = (
    ROOT / "scripts" / "build.sh",
    ROOT / "scripts" / "lib" / "common.sh",
    ROOT / "scripts" / "lib" / "fetch.sh",
    ROOT / "scripts" / "lib" / "patches.sh",
    ROOT / "scripts" / "lib" / "compile.sh",
    ROOT / "scripts" / "lib" / "package.sh",
    ROOT / "scripts" / "lib" / "menu.sh",
)


def read_build_sources() -> str:
    """Return the combined source text of scripts/build.sh and its scripts/lib/*.sh modules."""
    return "\n".join(path.read_text(encoding="utf-8") for path in BUILD_MODULES)
