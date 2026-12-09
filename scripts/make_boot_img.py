#!/usr/bin/env python3
"""Create and verify an AOSP Boot Image Header v4 (GKI 2.0) fastboot boot.img.

On GKI 2.0 devices such as Poco F5 (marble / SM8450), the boot partition carries
only the kernel Image plus a 4096-byte v4 header (ramdisk and DTB live in
init_boot / vendor_boot). AnyKernel3 ZIP remains the safest daily install method
because it preserves each ROM's original boot header metadata; this script builds
an optional fastboot-flashable GKI v4 boot.img for recovery/initial-flash use.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import struct
import sys
from pathlib import Path

BOOT_MAGIC = b"ANDROID!"
BOOT_HEADER_V4_VERSION = 4
BOOT_HEADER_V4_SIZE = 1584
BOOT_PAGE_SIZE = 4096
CMDLINE_SIZE = 1536  # BOOT_ARGS_SIZE (512) + BOOT_EXTRA_ARGS_SIZE (1024)

# <8s I I I I 4I I 1536s I = 1584 bytes
HEADER_V4_STRUCT = struct.Struct("<8sIIII4II1536sI")
assert HEADER_V4_STRUCT.size == BOOT_HEADER_V4_SIZE


class BootImageError(ValueError):
    """Raised when inputs or generated boot.img fail validation."""


def pack_os_version(os_version: str = "", os_patch_level: str = "") -> int:
    """Encode AOSP os_version (A.B.C) and os_patch_level (YYYY-MM) into uint32."""
    ver_bits = 0
    patch_bits = 0

    ver_text = (os_version or "").strip()
    if ver_text:
        m = re.fullmatch(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", ver_text)
        if not m:
            raise BootImageError(f"Invalid --os-version {ver_text!r}; expected A, A.B, or A.B.C (e.g. 16.0.0)")
        a = int(m.group(1))
        b = int(m.group(2) or 0)
        c = int(m.group(3) or 0)
        if not (0 <= a < 128 and 0 <= b < 128 and 0 <= c < 128):
            raise BootImageError(f"--os-version components must be 0..127, got {ver_text!r}")
        ver_bits = (a << 14) | (b << 7) | c

    patch_text = (os_patch_level or "").strip()
    if patch_text:
        m = re.fullmatch(r"(\d{4})-(\d{2})(?:-\d{2})?", patch_text)
        if not m:
            raise BootImageError(f"Invalid --os-patch-level {patch_text!r}; expected YYYY-MM (e.g. 2026-11)")
        year = int(m.group(1))
        month = int(m.group(2))
        if not (2000 <= year <= 2127 and 1 <= month <= 12):
            raise BootImageError(f"--os-patch-level out of range: {patch_text!r}")
        patch_bits = ((year - 2000) << 4) | month

    return (ver_bits << 11) | patch_bits


def unpack_os_version(packed: int) -> tuple[str, str]:
    """Decode uint32 AOSP os_version field back into (os_version, os_patch_level)."""
    ver_bits = (packed >> 11) & 0x1FFFFF
    patch_bits = packed & 0x7FF
    ver_str = ""
    if ver_bits:
        a = (ver_bits >> 14) & 0x7F
        b = (ver_bits >> 7) & 0x7F
        c = ver_bits & 0x7F
        ver_str = f"{a}.{b}.{c}"
    patch_str = ""
    if patch_bits:
        year = 2000 + ((patch_bits >> 4) & 0x7F)
        month = patch_bits & 0xF
        patch_str = f"{year:04d}-{month:02d}"
    return ver_str, patch_str


def _pad_to_page(length: int, page_size: int = BOOT_PAGE_SIZE) -> int:
    rem = length % page_size
    return 0 if rem == 0 else page_size - rem


def build_boot_img_v4(
    kernel_path: Path,
    output_path: Path,
    *,
    cmdline: str = "",
    os_version: str = "",
    os_patch_level: str = "",
    write_sha256: bool = False,
) -> dict[str, object]:
    """Package a kernel Image into an AOSP v4 boot.img and verify the result."""
    if not kernel_path.is_file():
        raise BootImageError(f"Kernel image not found: {kernel_path}")
    kernel_bytes = kernel_path.read_bytes()
    kernel_size = len(kernel_bytes)
    if kernel_size == 0:
        raise BootImageError(f"Kernel image is empty: {kernel_path}")

    cmdline_bytes = (cmdline or "").encode("utf-8")
    if len(cmdline_bytes) >= CMDLINE_SIZE:
        raise BootImageError(f"cmdline length ({len(cmdline_bytes)}) exceeds {CMDLINE_SIZE - 1} bytes")

    packed_os_ver = pack_os_version(os_version, os_patch_level)
    header = HEADER_V4_STRUCT.pack(
        BOOT_MAGIC,
        kernel_size,
        0,  # ramdisk_size (GKI v4 boot has no ramdisk)
        packed_os_ver,
        BOOT_HEADER_V4_SIZE,
        0,
        0,
        0,
        0,
        BOOT_HEADER_V4_VERSION,
        cmdline_bytes.ljust(CMDLINE_SIZE, b"\x00"),
        0,  # signature_size
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("wb") as out:
        out.write(header)
        out.write(b"\x00" * (BOOT_PAGE_SIZE - len(header)))
        out.write(kernel_bytes)
        out.write(b"\x00" * _pad_to_page(kernel_size))

    expected_kernel_sha = hashlib.sha256(kernel_bytes).hexdigest()
    info = verify_boot_img_v4(output_path, expected_kernel_sha256=expected_kernel_sha)

    if write_sha256:
        sha_path = output_path.with_name(output_path.name + ".sha256")
        sha_path.write_text(f"{info['boot_img_sha256']}  {output_path.name}\n", encoding="utf-8")
    return info


def verify_boot_img_v4(boot_path: Path, *, expected_kernel_sha256: str = "") -> dict[str, object]:
    """Parse and validate a v4 boot.img file."""
    data = boot_path.read_bytes()
    if len(data) < BOOT_PAGE_SIZE:
        raise BootImageError(f"{boot_path.name} is smaller than one {BOOT_PAGE_SIZE}-byte page")

    (
        magic,
        kernel_size,
        ramdisk_size,
        packed_os_ver,
        header_size,
        _r0,
        _r1,
        _r2,
        _r3,
        header_version,
        cmdline_raw,
        signature_size,
    ) = HEADER_V4_STRUCT.unpack_from(data, 0)

    if magic != BOOT_MAGIC:
        raise BootImageError(f"Invalid boot magic: {magic!r}")
    if header_version != BOOT_HEADER_V4_VERSION:
        raise BootImageError(f"Expected boot header v4, got v{header_version}")
    if header_size != BOOT_HEADER_V4_SIZE:
        raise BootImageError(f"Expected header_size {BOOT_HEADER_V4_SIZE}, got {header_size}")
    if kernel_size == 0 or BOOT_PAGE_SIZE + kernel_size > len(data):
        raise BootImageError(f"Truncated kernel payload in {boot_path.name}")

    payload = data[BOOT_PAGE_SIZE : BOOT_PAGE_SIZE + kernel_size]
    kernel_sha = hashlib.sha256(payload).hexdigest()
    if expected_kernel_sha256 and kernel_sha != expected_kernel_sha256:
        raise BootImageError(f"Embedded kernel SHA-256 mismatch: {kernel_sha} != {expected_kernel_sha256}")

    os_ver, patch_lvl = unpack_os_version(packed_os_ver)
    return {
        "name": boot_path.name,
        "header_version": header_version,
        "page_size": BOOT_PAGE_SIZE,
        "kernel_size": kernel_size,
        "ramdisk_size": ramdisk_size,
        "signature_size": signature_size,
        "os_version": os_ver,
        "os_patch_level": patch_lvl,
        "cmdline": cmdline_raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace"),
        "size_bytes": len(data),
        "kernel_sha256": kernel_sha,
        "boot_img_sha256": hashlib.sha256(data).hexdigest(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", type=Path, required=True, help="Path to compiled kernel Image")
    parser.add_argument("--output", type=Path, required=True, help="Destination boot.img path")
    parser.add_argument("--cmdline", default="", help="Optional kernel command line")
    parser.add_argument("--os-version", default="", help="Optional Android OS version (e.g. 16.0.0)")
    parser.add_argument("--os-patch-level", default="", help="Optional security patch level (e.g. 2026-11)")
    parser.add_argument("--write-sha256", action="store_true", help="Write <output>.sha256 beside the image")
    args = parser.parse_args(argv)

    try:
        info = build_boot_img_v4(
            args.kernel,
            args.output,
            cmdline=args.cmdline,
            os_version=args.os_version,
            os_patch_level=args.os_patch_level,
            write_sha256=args.write_sha256,
        )
    except BootImageError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    print(
        f"Built GKI v4 boot image: {info['name']} "
        f"({info['size_bytes']} bytes, kernel={info['kernel_size']} bytes, sha256={str(info['boot_img_sha256'])[:16]}...)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
