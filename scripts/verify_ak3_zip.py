#!/usr/bin/env python3
"""Post-build integrity verifier for packaged AnyKernel3 ZIP archives.

Runs right after packaging (before hashing, GitHub Release upload, or Telegram
publication) to catch corrupt/empty kernel images, missing AK3 files, unexpanded
template placeholders, SHA-1 mismatches in menu patches, or mismatched extras
(ntsync.sh / tweaks.env / restore template).
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import zipfile
import zlib
from pathlib import Path

ARM64_MAGIC = b"ARMd"
ARM64_MAGIC_OFFSET = 0x38
GZIP_MAGIC = b"\x1f\x8b"
SEVENZ_MAGIC = b"7z\xbc\xaf\x27\x1c"

UNEXPANDED_PLACEHOLDERS = (
    "__KERNEL_STRING__",
    "__DEVICE_NAME_1__",
    "__DEVICE_NAME_2__",
)
INCLUDE_RE = re.compile(r"(?m)^#\s*@include\s+[A-Za-z0-9._/-]+\s*$")
SHA1_HEX_RE = re.compile(r"^[0-9a-fA-F]{40}$")
SHA1_STOCK_RE = re.compile(r'(?m)^SHA1_STOCK=["\']?([0-9a-fA-F]{40})["\']?\s*$')
DEVICE_NAME1_RE = re.compile(r"(?m)^device\.name1=['\"]?([^\s'\"#]+)['\"]?\s*$")

COMMON_REQUIRED = (
    "anykernel.sh",
    "META-INF/com/google/android/update-binary",
    "META-INF/com/google/android/updater-script",
)
STANDARD_TOOLS_REQUIRED = (
    "tools/ak3-core.sh",
    "tools/busybox",
    "tools/magiskboot",
)
MENU_REQUIRED = (
    "bs_patches/managers.txt",
    "bs_patches/sha1.env",
    "tools/hpatchz",
    "tools/keycheck",
)
RESTORE_REQUIRED = (
    "extras/restore/anykernel.sh",
    "extras/restore/META-INF/com/google/android/update-binary",
    "extras/restore/META-INF/com/google/android/updater-script",
)
KERNEL_IMAGE_CANDIDATES = ("Image", "Image.gz", "Image.gz-dtb")


def _decompress_gzip_prefix(data: bytes, max_bytes: int = 128) -> bytes | None:
    """Decompress the start of a gzip stream, tolerating trailing appended DTBs."""
    if not data.startswith(GZIP_MAGIC):
        return None
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = dec.decompress(data[:65536], max_bytes)
        if len(out) < max_bytes and not dec.eof:
            out += dec.decompress(data[65536:262144], max_bytes - len(out))
        return out
    except zlib.error:
        return None


def _is_valid_arm64_kernel_image(name: str, data: bytes) -> tuple[bool, str]:
    """Validate that `data` is a raw or gzip-compressed ARM64 Linux Image."""
    if name in ("Image.gz", "Image.gz-dtb"):
        if not data.startswith(GZIP_MAGIC):
            return False, f"{name} does not start with gzip magic bytes"
        prefix = _decompress_gzip_prefix(data, ARM64_MAGIC_OFFSET + 8)
        if prefix is None:
            return False, f"{name} failed gzip decompression"
        if len(prefix) < ARM64_MAGIC_OFFSET + 4 or prefix[ARM64_MAGIC_OFFSET : ARM64_MAGIC_OFFSET + 4] != ARM64_MAGIC:
            return False, f"{name} decompressed header is missing ARM64 'ARMd' magic at offset 0x38"
        return True, "gzip-arm64"

    # Raw `Image` may be uncompressed ARM64 Image or gzip-wrapped ARM64 Image.
    if len(data) >= ARM64_MAGIC_OFFSET + 4 and data[ARM64_MAGIC_OFFSET : ARM64_MAGIC_OFFSET + 4] == ARM64_MAGIC:
        return True, "raw-arm64"
    if data.startswith(GZIP_MAGIC):
        prefix = _decompress_gzip_prefix(data, ARM64_MAGIC_OFFSET + 8)
        if prefix is not None and len(prefix) >= ARM64_MAGIC_OFFSET + 4:
            if prefix[ARM64_MAGIC_OFFSET : ARM64_MAGIC_OFFSET + 4] == ARM64_MAGIC:
                return True, "gzip-arm64"
        return False, f"{name} has gzip header but decompressed payload is missing ARM64 'ARMd' magic"
    return False, f"{name} is missing ARM64 'ARMd' magic at offset 0x38 (and is not gzip-compressed)"


def _parse_config_flags(config_path: Path) -> dict[str, int]:
    """Extract NTSYNC and post-boot tweaks flags from a kernel `.config` file."""
    text = config_path.read_text(encoding="utf-8", errors="replace")
    has_ntsync = 1 if re.search(r"(?m)^CONFIG_NTSYNC=y$", text) else 0
    has_mglru = 1 if re.search(r"(?m)^CONFIG_LRU_GEN=y$", text) else 0
    has_bbr = 1 if re.search(r"(?m)^CONFIG_TCP_CONG_BBR=y$", text) else 0
    has_zstd = 0
    has_lz4 = 0
    if re.search(r"(?m)^CONFIG_ZRAM=(?:y|m)$", text):
        if re.search(r"(?m)^CONFIG_(?:CRYPTO_ZSTD|ZRAM_DEF_COMP_ZSTD)=(?:y|m)$", text):
            has_zstd = 1
        if re.search(r"(?m)^CONFIG_(?:CRYPTO_LZ4|ZRAM_DEF_COMP_LZ4)=(?:y|m)$", text):
            has_lz4 = 1
    return {
        "ntsync": has_ntsync,
        "mglru": has_mglru,
        "bbr": has_bbr,
        "zstd": has_zstd,
        "lz4": has_lz4,
    }


def _check_template_text(label: str, text: str, errors: list[str], require_ak3_fields: bool = False) -> None:
    for placeholder in UNEXPANDED_PLACEHOLDERS:
        if placeholder in text:
            errors.append(f"{label} contains unexpanded placeholder {placeholder}")
    if INCLUDE_RE.search(text):
        errors.append(f"{label} contains an unexpanded # @include directive")
    if require_ak3_fields:
        if "BLOCK=boot;" not in text:
            errors.append(f"{label} is missing 'BLOCK=boot;'")
        if not DEVICE_NAME1_RE.search(text):
            errors.append(f"{label} is missing a non-empty device.name1=")


def verify_zip(
    zip_path: Path,
    *,
    kind: str = "plain",
    config_file: Path | None = None,
    post_boot_tweaks: bool | None = None,
    expect_restore: bool = False,
    require_entries: list[str] | None = None,
    min_image_bytes: int = 4096,
) -> list[str]:
    """Return a list of integrity errors (empty list means verification passed)."""
    errors: list[str] = []
    if kind not in ("plain", "menu", "pzqqt-7z"):
        return [f"Unsupported verification kind: {kind!r}"]
    if not zip_path.is_file() or zip_path.stat().st_size == 0:
        return [f"ZIP is missing or empty: {zip_path}"]

    try:
        zf = zipfile.ZipFile(zip_path, "r")
    except (OSError, zipfile.BadZipFile) as exc:
        return [f"Failed to open ZIP {zip_path}: {exc}"]

    with zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            errors.append(f"CRC check failed for member: {bad_member}")
            return errors

        infos = zf.infolist()
        seen: set[str] = set()
        info_map: dict[str, zipfile.ZipInfo] = {}
        for info in infos:
            name = info.filename
            if name in seen:
                errors.append(f"Duplicate ZIP entry: {name}")
            seen.add(name)
            info_map[name] = info

            parts = name.split("/")
            if name.startswith("/") or ".." in parts:
                errors.append(f"Unsafe path in ZIP: {name}")
            if name == ".git" or name.startswith(".git/") or "/.git/" in name:
                errors.append(f"Leaked .git metadata in ZIP: {name}")
            if name.endswith(".placeholder"):
                errors.append(f"Leaked placeholder file in ZIP: {name}")

        def require_nonempty(entry: str) -> bool:
            info = info_map.get(entry)
            if info is None:
                errors.append(f"Missing required entry: {entry}")
                return False
            if info.file_size <= 0:
                errors.append(f"Required entry is empty (0 bytes): {entry}")
                return False
            return True

        for entry in COMMON_REQUIRED:
            require_nonempty(entry)

        if kind in ("plain", "menu"):
            for entry in STANDARD_TOOLS_REQUIRED:
                require_nonempty(entry)

            present_images = [c for c in KERNEL_IMAGE_CANDIDATES if c in info_map]
            if not present_images:
                errors.append("ZIP contains no kernel image (Image, Image.gz, or Image.gz-dtb)")
            else:
                img_name = present_images[0]
                img_bytes = zf.read(img_name)
                if len(img_bytes) < min_image_bytes:
                    errors.append(
                        f"Kernel image {img_name} is suspiciously small ({len(img_bytes)} bytes < {min_image_bytes})"
                    )
                else:
                    ok_img, img_msg = _is_valid_arm64_kernel_image(img_name, img_bytes)
                    if not ok_img:
                        errors.append(img_msg)

            if "anykernel.sh" in info_map:
                ak_text = zf.read("anykernel.sh").decode("utf-8", errors="replace")
                _check_template_text("anykernel.sh", ak_text, errors, require_ak3_fields=True)

            if kind == "menu":
                for entry in MENU_REQUIRED:
                    require_nonempty(entry)

                if "Image" not in info_map:
                    errors.append("Menu ZIP must contain uncompressed/stock 'Image' for hpatchz")
                elif "bs_patches/sha1.env" in info_map:
                    sha1_env = zf.read("bs_patches/sha1.env").decode("utf-8", errors="replace")
                    m_sha = SHA1_STOCK_RE.search(sha1_env)
                    if not m_sha:
                        errors.append("bs_patches/sha1.env is missing valid SHA1_STOCK=<40-hex>")
                        stock_sha1 = ""
                    else:
                        stock_sha1 = m_sha.group(1).lower()
                        actual_sha1 = hashlib.sha1(zf.read("Image")).hexdigest().lower()
                        if actual_sha1 != stock_sha1:
                            errors.append(
                                f"SHA1_STOCK mismatch: sha1.env has {stock_sha1} but Image is {actual_sha1}"
                            )
                else:
                    stock_sha1 = ""

                if "bs_patches/managers.txt" in info_map:
                    mgr_lines = [
                        ln.strip()
                        for ln in zf.read("bs_patches/managers.txt").decode("utf-8", errors="replace").splitlines()
                        if ln.strip()
                    ]
                    if not mgr_lines:
                        errors.append("bs_patches/managers.txt has no manager entries")
                    for idx, line in enumerate(mgr_lines, 1):
                        fields = line.split(";")
                        if len(fields) != 4:
                            errors.append(f"bs_patches/managers.txt line {idx} must have 4 ';'-separated fields")
                            continue
                        key, display, sha_m, sha_s = fields
                        if not key or not display:
                            errors.append(f"bs_patches/managers.txt line {idx} has empty key or display name")
                            continue
                        if not SHA1_HEX_RE.match(sha_m):
                            errors.append(f"bs_patches/managers.txt line {idx} has invalid manager SHA-1: {sha_m!r}")
                        elif stock_sha1 and sha_m.lower() == stock_sha1:
                            errors.append(f"bs_patches/managers.txt line {idx} manager SHA-1 equals SHA1_STOCK")
                        require_nonempty(f"bs_patches/{key}.p")
                        if sha_s and sha_s != "-":
                            if not SHA1_HEX_RE.match(sha_s):
                                errors.append(f"bs_patches/managers.txt line {idx} has invalid SUSFS SHA-1: {sha_s!r}")
                            elif stock_sha1 and sha_s.lower() == stock_sha1:
                                errors.append(f"bs_patches/managers.txt line {idx} SUSFS SHA-1 equals SHA1_STOCK")
                            require_nonempty(f"bs_patches/{key}-susfs.p")
        else:
            # pzqqt-7z (Marble-Melt / Bouquet)
            if "Image.7z" in info_map:
                if info_map["Image.7z"].file_size < min_image_bytes:
                    errors.append(
                        f"Image.7z is suspiciously small ({info_map['Image.7z'].file_size} bytes < {min_image_bytes})"
                    )
                else:
                    hdr = zf.read("Image.7z")[:6]
                    if hdr != SEVENZ_MAGIC:
                        errors.append("Image.7z does not have valid 7z magic header")
            else:
                present_images = [c for c in KERNEL_IMAGE_CANDIDATES if c in info_map]
                if not present_images:
                    errors.append("pzqqt ZIP contains neither Image.7z nor Image/Image.gz/Image.gz-dtb")
                else:
                    img_name = present_images[0]
                    img_bytes = zf.read(img_name)
                    if len(img_bytes) < min_image_bytes:
                        errors.append(
                            f"Kernel image {img_name} is suspiciously small ({len(img_bytes)} bytes < {min_image_bytes})"
                        )
                    else:
                        ok_img, img_msg = _is_valid_arm64_kernel_image(img_name, img_bytes)
                        if not ok_img:
                            errors.append(img_msg)

            for archive_name in ("_modules_hyperos.7z", "_dtb.7z"):
                if archive_name in info_map:
                    if info_map[archive_name].file_size <= 0:
                        errors.append(f"{archive_name} is empty (0 bytes)")
                    elif zf.read(archive_name)[:6] != SEVENZ_MAGIC:
                        errors.append(f"{archive_name} does not have valid 7z magic header")

            if "anykernel.sh" in info_map:
                ak_text = zf.read("anykernel.sh").decode("utf-8", errors="replace")
                _check_template_text("anykernel.sh", ak_text, errors, require_ak3_fields=False)

        for req in require_entries or ():
            if require_nonempty(req) and req.endswith(".7z"):
                if zf.read(req)[:6] != SEVENZ_MAGIC:
                    errors.append(f"{req} does not have valid 7z magic header")

        if expect_restore:
            for entry in RESTORE_REQUIRED:
                require_nonempty(entry)
            if "extras/restore/anykernel.sh" in info_map:
                restore_text = zf.read("extras/restore/anykernel.sh").decode("utf-8", errors="replace")
                _check_template_text("extras/restore/anykernel.sh", restore_text, errors, require_ak3_fields=True)

        if "extras/kb-check.sh" in info_map:
            if info_map["extras/kb-check.sh"].file_size == 0:
                errors.append("extras/kb-check.sh is empty")
            else:
                check_text = zf.read("extras/kb-check.sh").decode("utf-8", errors="replace")
                if "# managed-by: kernel-builder-check" not in check_text:
                    errors.append("extras/kb-check.sh is missing '# managed-by: kernel-builder-check' header")

        if config_file is not None and config_file.is_file():
            flags = _parse_config_flags(config_file)
            has_ntsync_entry = "extras/ntsync.sh" in info_map
            if flags["ntsync"] == 1:
                if not has_ntsync_entry:
                    errors.append("CONFIG_NTSYNC=y is enabled in .config, but extras/ntsync.sh is missing from ZIP")
                else:
                    ntsync_text = zf.read("extras/ntsync.sh").decode("utf-8", errors="replace")
                    if "# managed-by: kernel-builder-ntsync" not in ntsync_text:
                        errors.append("extras/ntsync.sh is missing '# managed-by: kernel-builder-ntsync' header")
            elif has_ntsync_entry:
                errors.append("CONFIG_NTSYNC=y is NOT enabled in .config, but extras/ntsync.sh was bundled in ZIP")

            if post_boot_tweaks is not None:
                has_tweaks_entry = "extras/tweaks.env" in info_map
                any_tweak = (flags["mglru"] + flags["bbr"] + flags["zstd"] + flags["lz4"]) > 0
                if not post_boot_tweaks:
                    if has_tweaks_entry:
                        errors.append("post_boot_tweaks is disabled, but extras/tweaks.env was bundled in ZIP")
                elif any_tweak:
                    if not has_tweaks_entry:
                        errors.append("post_boot_tweaks is enabled with supported configs, but extras/tweaks.env is missing")
                    else:
                        tw_text = zf.read("extras/tweaks.env").decode("utf-8", errors="replace")
                        expected_pairs = (
                            f"HAS_MGLRU={flags['mglru']}",
                            f"HAS_BBR={flags['bbr']}",
                            f"HAS_ZSTD={flags['zstd']}",
                            f"HAS_LZ4={flags['lz4']}",
                        )
                        for pair in expected_pairs:
                            if not re.search(rf"(?m)^{re.escape(pair)}$", tw_text):
                                errors.append(f"extras/tweaks.env is missing expected '{pair}'")
                elif has_tweaks_entry:
                    errors.append("No tweakable kernel configs are enabled, but extras/tweaks.env was bundled in ZIP")

    return errors


def _parse_bool(value: str) -> bool:
    low = value.strip().lower()
    if low in ("true", "1", "yes", "on"):
        return True
    if low in ("false", "0", "no", "off"):
        return False
    raise argparse.ArgumentTypeError(f"Invalid boolean value: {value!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify packaged AnyKernel3 ZIP integrity.")
    parser.add_argument("zip_path", type=Path, help="Path to packaged AnyKernel3 .zip archive")
    parser.add_argument(
        "--kind",
        choices=("plain", "menu", "pzqqt-7z"),
        default="plain",
        help="Archive structure kind (default: plain)",
    )
    parser.add_argument("--config-file", type=Path, default=None, help="Kernel .config path to cross-check extras")
    parser.add_argument(
        "--post-boot-tweaks",
        type=_parse_bool,
        default=None,
        help="Whether post-boot tweaks prompt was enabled (true/false)",
    )
    parser.add_argument(
        "--expect-restore",
        action="store_true",
        help="Require extras/restore/ on-device restore ZIP template to be present",
    )
    parser.add_argument(
        "--require-entry",
        action="append",
        default=[],
        help="Additional archive entry that must exist and be non-empty (repeatable)",
    )
    parser.add_argument(
        "--min-image-bytes",
        type=int,
        default=4096,
        help="Minimum acceptable byte size for the packaged kernel image (default: 4096)",
    )
    args = parser.parse_args(argv)

    errors = verify_zip(
        args.zip_path,
        kind=args.kind,
        config_file=args.config_file,
        post_boot_tweaks=args.post_boot_tweaks,
        expect_restore=args.expect_restore,
        require_entries=args.require_entry,
        min_image_bytes=args.min_image_bytes,
    )
    if errors:
        print(f"AK3 ZIP verification FAILED for {args.zip_path.name}:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"AK3 ZIP verification passed ({args.kind}): {args.zip_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
