#!/usr/bin/env python3
"""Render an AnyKernel3 template: inline `# @include <file>` directives and fill __PLACEHOLDER__ values."""

from __future__ import annotations

import os
import pathlib
import re
import sys

INCLUDE_RE = re.compile(r"(?m)^#\s*@include\s+([A-Za-z0-9._/-]+)\s*$")


def shell_single_quoted_value(value: str) -> str:
    # The AnyKernel properties block is a shell single-quoted string.
    return value.replace("'", "'\\''")


def expand_includes(source: str, base_dir: pathlib.Path) -> str:
    """Inline `# @include <relative-file>` snippets located inside base_dir."""
    resolved_base = base_dir.resolve()

    def _replace(match: re.Match[str]) -> str:
        rel = match.group(1)
        target = (resolved_base / rel).resolve()
        try:
            target.relative_to(resolved_base)
        except ValueError as exc:
            raise SystemExit(f"Include path escapes template directory: {rel}") from exc
        if not target.is_file():
            raise SystemExit(f"Missing AnyKernel include file: {rel}")
        return target.read_text(encoding="utf-8").rstrip("\n")

    return INCLUDE_RE.sub(_replace, source)


def render_template(template_path: pathlib.Path, values: dict[str, str]) -> str:
    source = template_path.read_text(encoding="utf-8")
    source = expand_includes(source, template_path.parent)
    pattern = re.compile("|".join(re.escape(key) for key in values))
    source = pattern.sub(lambda match: values[match.group(0)], source)
    if any(placeholder in source for placeholder in values):
        raise SystemExit("Unexpanded AnyKernel template placeholder remains")
    if INCLUDE_RE.search(source):
        raise SystemExit("Unexpanded AnyKernel @include directive remains")
    return source


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: render_ak3.py <template> <destination>")
    template_path = pathlib.Path(sys.argv[1])
    values = {
        "__KERNEL_STRING__": shell_single_quoted_value(os.environ["AK_KERNEL_STRING"]),
        "__DEVICE_NAME_1__": shell_single_quoted_value(os.environ["AK_DEVICE_NAME_1"]),
        "__DEVICE_NAME_2__": shell_single_quoted_value(os.environ["AK_DEVICE_NAME_2"]),
    }
    rendered = render_template(template_path, values)
    pathlib.Path(sys.argv[2]).write_text(rendered, encoding="utf-8")


if __name__ == "__main__":
    main()
