#!/usr/bin/env python3
"""Unit tests for scripts/prepare_marble_melt.py."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import prepare_marble_melt as prep  # noqa: E402

FAKE_ELF = b"\x7fELF" + b"\x00" * 256
FAKE_DTB = b"\xd0\x0d\xfe\xed" + b"\x00" * 256
FAKE_IMAGE = b"ARM64_KERNEL_IMAGE" + b"\xaa" * 256
MAKE_PACKAGE_STUB = """#!/usr/bin/env python3
VMLINUX_SYMVERS_FILE = '/home/pzqqt/working/android_kernel_xiaomi_marble/out/vmlinux.symvers'
SIGN_ZIP = False
PACKAGE_NAME_MULTI = "Melt-marble-%s-multi.zip"
"""

FAKE_7ZA_SCRIPT = """#!/usr/bin/env python3
import stat
import sys
import zipfile
from pathlib import Path

cmd = sys.argv[1]
if cmd == "l":
    archive = Path(sys.argv[-1])
    print("----------")
    with zipfile.ZipFile(archive, "r") as zf:
        for info in zf.infolist():
            mode = (info.external_attr >> 16) & 0o170000
            is_link = stat.S_ISLNK(mode)
            print(f"Path = {info.filename}")
            print(f"Mode = {'lrwxrwxrwx' if is_link else '-rw-r--r--'}")
            if is_link:
                print("Symbolic Link = /etc/passwd")
            print("")
    sys.exit(0)
elif cmd == "x":
    out_dir = None
    for arg in sys.argv[2:]:
        if arg.startswith("-o"):
            out_dir = Path(arg[2:])
    archive = Path(sys.argv[-1])
    assert out_dir is not None
    with zipfile.ZipFile(archive, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            target = out_dir / info.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info))
    sys.exit(0)
sys.exit(2)
"""


def _write_zip(path: Path, entries: dict[str, bytes | tuple[bytes, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for name, payload in entries.items():
            if isinstance(payload, tuple):
                data, ext_attr = payload
                info = zipfile.ZipInfo(name)
                info.external_attr = ext_attr
                zf.writestr(info, data)
            else:
                zf.writestr(name, payload)


def _make_fake_7za(tmp: Path) -> str:
    shim = tmp / "fake_7za.py"
    shim.write_text(FAKE_7ZA_SCRIPT, encoding="utf-8")
    shim.chmod(0o755)
    return str(shim)


def _make_ak3_checkout(ak3: Path) -> None:
    (ak3 / "_dtb").mkdir(parents=True, exist_ok=True)
    (ak3 / "_dtb" / "dtb").write_bytes(b"placeholder")
    (ak3 / "_dtb" / "dtbo-0.img").write_bytes(b"placeholder")
    (ak3 / "_modules_hyperos" / "_vendor_boot_modules").mkdir(parents=True, exist_ok=True)
    (ak3 / "_modules_hyperos" / "_vendor_dlkm_modules").mkdir(parents=True, exist_ok=True)
    (ak3 / "_modules_hyperos" / "_vendor_boot_modules" / "dummy.ko").write_bytes(b"placeholder")
    (ak3 / "_modules_hyperos" / "_vendor_dlkm_modules" / "dummy.ko").write_bytes(b"placeholder")
    (ak3 / "bs_patches").mkdir(parents=True, exist_ok=True)
    (ak3 / "bs_patches" / "ksu.p").write_bytes(b"placeholder")
    (ak3 / "bs_patches" / "susfs.p").write_bytes(b"placeholder")
    (ak3 / "Image").write_bytes(b"placeholder")
    (ak3 / "Image_ksu").write_bytes(b"placeholder")
    (ak3 / "Image_susfs").write_bytes(b"placeholder")
    (ak3 / "anykernel.sh").write_text("#!/sbin/sh\n", encoding="utf-8")
    (ak3 / "make_package.py").write_text(MAKE_PACKAGE_STUB, encoding="utf-8")


def _make_dist_dir(dist: Path, *, include_susfs: bool = True) -> Path:
    dist.mkdir(parents=True, exist_ok=True)
    (dist / "Image").write_bytes(FAKE_IMAGE + b"STOCK")
    (dist / "Image_ksu").write_bytes(FAKE_IMAGE + b"KSU__")
    if include_susfs:
        (dist / "Image_susfs").write_bytes(FAKE_IMAGE + b"SUSFS")
    symvers = dist / "Image_vmlinux.symvers"
    symvers.write_text("0x12345678\tprintk\tvmlinux\tEXPORT_SYMBOL\n", encoding="utf-8")
    return symvers


def _make_release_zip(
    tmp: Path,
    *,
    mods_entries: dict[str, bytes | tuple[bytes, int]] | None = None,
    dtb_entries: dict[str, bytes | tuple[bytes, int]] | None = None,
    include_mods: bool = True,
    include_dtb: bool = True,
    extra_zip_entries: dict[str, bytes | tuple[bytes, int]] | None = None,
) -> Path:
    if mods_entries is None:
        mods_entries = {
            "_vendor_boot_modules/modules.load": b"goodix_core.ko\n",
            "_vendor_boot_modules/modules.load.recovery": b"goodix_core.ko\n",
            "_vendor_boot_modules/goodix_core.ko": FAKE_ELF,
            "_vendor_dlkm_modules/modules.load": b"qca_cld3_wlan.ko\n",
            "_vendor_dlkm_modules/qca_cld3_wlan.ko": FAKE_ELF,
            "_alt/OSS-msm_drm.ko": FAKE_ELF,
        }
    if dtb_entries is None:
        dtb_entries = {
            "dtb": FAKE_DTB,
            "dtbo-0.img": FAKE_DTB,
            "dtbo-1.img": FAKE_DTB,
        }

    mods_7z = tmp / "seed_mods.7z"
    dtb_7z = tmp / "seed_dtb.7z"
    _write_zip(mods_7z, mods_entries)
    _write_zip(dtb_7z, dtb_entries)

    outer: dict[str, bytes | tuple[bytes, int]] = {"anykernel.sh": b"#!/sbin/sh\n"}
    if include_mods:
        outer["_modules_hyperos.7z"] = mods_7z.read_bytes()
    if include_dtb:
        outer["_dtb.7z"] = dtb_7z.read_bytes()
    if extra_zip_entries:
        outer.update(extra_zip_entries)

    release_zip = tmp / "Melt-marble-v5.3-multi.zip"
    _write_zip(release_zip, outer)
    return release_zip


class PrepareMarbleMeltTests(unittest.TestCase):
    def test_validate_release_zip_url_accepts_https_and_rejects_unsafe_values(self) -> None:
        self.assertEqual(prep.validate_release_zip_url("   "), "")
        self.assertEqual(
            prep.validate_release_zip_url(" https://example.com/releases/Melt-marble-v5.3.zip "),
            "https://example.com/releases/Melt-marble-v5.3.zip",
        )
        for bad in (
            "http://example.com/Melt.zip",
            "file:///tmp/Melt.zip",
            "https://user:pass@example.com/Melt.zip",
            "https://localhost/Melt.zip",
            "https://127.0.0.1/Melt.zip",
            "https://169.254.169.254/latest/meta-data",
            "https://example.com/Melt.zip --extra",
            "https://example.com/Melt.zip\necho pwn",
        ):
            with self.assertRaises(prep.PrepareError, msg=f"Should reject {bad!r}"):
                prep.validate_release_zip_url(bad)

    def test_prepare_marble_melt_populates_payloads_images_and_symvers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            shim = _make_fake_7za(tmp)
            ak3 = tmp / "pzqqt-ak3"
            dist = tmp / "dist"
            _make_ak3_checkout(ak3)
            symvers = _make_dist_dir(dist, include_susfs=True)
            release_zip = _make_release_zip(tmp)

            result = prep.prepare_marble_melt(release_zip, ak3, dist, symvers, seven_zip_bin=shim)

            self.assertEqual(result["modules"]["vendor_boot_ko"], 1)
            self.assertEqual(result["modules"]["vendor_dlkm_ko"], 1)
            self.assertEqual(result["modules"]["alt_ko"], 1)
            self.assertTrue(result["has_susfs"])
            self.assertFalse((ak3 / "_modules_hyperos" / "_vendor_boot_modules" / "dummy.ko").exists())
            self.assertFalse((ak3 / "_modules_hyperos" / "_vendor_dlkm_modules" / "dummy.ko").exists())
            self.assertTrue((ak3 / "_modules_hyperos" / "_vendor_boot_modules" / "goodix_core.ko").is_file())
            self.assertEqual((ak3 / "_dtb" / "dtb").read_bytes(), FAKE_DTB)
            self.assertEqual((ak3 / "Image").read_bytes(), FAKE_IMAGE + b"STOCK")
            self.assertEqual((ak3 / "Image_ksu").read_bytes(), FAKE_IMAGE + b"KSU__")
            self.assertEqual((ak3 / "Image_susfs").read_bytes(), FAKE_IMAGE + b"SUSFS")
            self.assertFalse((ak3 / "bs_patches" / "ksu.p").exists())
            self.assertFalse((ak3 / "bs_patches" / "susfs.p").exists())

            patched = (ak3 / "make_package.py").read_text(encoding="utf-8")
            self.assertIn(f"VMLINUX_SYMVERS_FILE = {str(symvers.resolve())!r}", patched)
            self.assertNotIn("/home/pzqqt/working/", patched)
            self.assertIn('PACKAGE_NAME_MULTI = "Glow-Kernel-%s.zip"', patched)
            self.assertNotIn("-multi.zip", patched)

    def test_prepare_marble_melt_deletes_placeholder_image_susfs_when_susfs_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            shim = _make_fake_7za(tmp)
            ak3 = tmp / "pzqqt-ak3"
            dist = tmp / "dist"
            _make_ak3_checkout(ak3)
            symvers = _make_dist_dir(dist, include_susfs=False)
            release_zip = _make_release_zip(tmp)

            result = prep.prepare_marble_melt(release_zip, ak3, dist, symvers, seven_zip_bin=shim)
            self.assertFalse(result["has_susfs"])
            self.assertFalse((ak3 / "Image_susfs").exists())

    def test_rejects_placeholder_files_and_missing_nested_archives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            shim = _make_fake_7za(tmp)
            ak3 = tmp / "pzqqt-ak3"
            dist = tmp / "dist"
            _make_ak3_checkout(ak3)
            symvers = _make_dist_dir(dist, include_susfs=False)

            missing_dtb = _make_release_zip(tmp, include_dtb=False)
            with self.assertRaisesRegex(prep.PrepareError, "_dtb.7z"):
                prep.prepare_marble_melt(missing_dtb, ak3, dist, symvers, seven_zip_bin=shim)

            placeholder_dtb = _make_release_zip(tmp, dtb_entries={"dtb": b"placeholder"})
            with self.assertRaisesRegex(prep.PrepareError, "Placeholder"):
                prep.prepare_marble_melt(placeholder_dtb, ak3, dist, symvers, seven_zip_bin=shim)

            dummy_ko_zip = _make_release_zip(
                tmp,
                mods_entries={
                    "_vendor_boot_modules/modules.load": b"dummy.ko\n",
                    "_vendor_boot_modules/modules.load.recovery": b"dummy.ko\n",
                    "_vendor_boot_modules/dummy.ko": FAKE_ELF,
                    "_vendor_dlkm_modules/modules.load": b"qca.ko\n",
                    "_vendor_dlkm_modules/qca.ko": FAKE_ELF,
                },
            )
            with self.assertRaisesRegex(prep.PrepareError, "dummy.ko"):
                prep.prepare_marble_melt(dummy_ko_zip, ak3, dist, symvers, seven_zip_bin=shim)

    def test_rejects_path_traversal_and_symlinks_in_zip_and_7z(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            shim = _make_fake_7za(tmp)
            ak3 = tmp / "pzqqt-ak3"
            dist = tmp / "dist"
            _make_ak3_checkout(ak3)
            symvers = _make_dist_dir(dist, include_susfs=False)

            zip_slip = _make_release_zip(tmp, extra_zip_entries={"../evil.txt": b"boom"})
            with self.assertRaisesRegex(prep.PrepareError, "Unsafe path"):
                prep.prepare_marble_melt(zip_slip, ak3, dist, symvers, seven_zip_bin=shim)

            symlink_attr = (stat.S_IFLNK | 0o777) << 16
            zip_symlink = _make_release_zip(tmp, extra_zip_entries={"link": (b"/etc/passwd", symlink_attr)})
            with self.assertRaisesRegex(prep.PrepareError, "Symlink"):
                prep.prepare_marble_melt(zip_symlink, ak3, dist, symvers, seven_zip_bin=shim)

            sevenz_traversal = _make_release_zip(tmp, dtb_entries={"../dtb": FAKE_DTB})
            with self.assertRaisesRegex(prep.PrepareError, "Unsafe path"):
                prep.prepare_marble_melt(sevenz_traversal, ak3, dist, symvers, seven_zip_bin=shim)

            sevenz_symlink = _make_release_zip(tmp, dtb_entries={"dtb": (b"/etc/passwd", symlink_attr)})
            with self.assertRaisesRegex(prep.PrepareError, "Symlink"):
                prep.prepare_marble_melt(sevenz_symlink, ak3, dist, symvers, seven_zip_bin=shim)

    def test_cli_check_url_mode(self) -> None:
        ok = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "prepare_marble_melt.py"), "--check-url", "https://example.com/Melt.zip"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertEqual(ok.stdout.strip(), "https://example.com/Melt.zip")

        bad = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "prepare_marble_melt.py"), "--check-url", "http://example.com/Melt.zip"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(bad.returncode, 0)

    @unittest.skipUnless(shutil.which("7za") or shutil.which("7z"), "7za/7z not installed")
    def test_real_7za_round_trip(self) -> None:
        seven_zip = shutil.which("7za") or shutil.which("7z")
        assert seven_zip is not None
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            mods_src = tmp / "src_mods"
            (mods_src / "_vendor_boot_modules").mkdir(parents=True)
            (mods_src / "_vendor_dlkm_modules").mkdir(parents=True)
            (mods_src / "_vendor_boot_modules" / "modules.load").write_text("a.ko\n", encoding="utf-8")
            (mods_src / "_vendor_boot_modules" / "modules.load.recovery").write_text("a.ko\n", encoding="utf-8")
            (mods_src / "_vendor_boot_modules" / "a.ko").write_bytes(FAKE_ELF)
            (mods_src / "_vendor_dlkm_modules" / "modules.load").write_text("b.ko\n", encoding="utf-8")
            (mods_src / "_vendor_dlkm_modules" / "b.ko").write_bytes(FAKE_ELF)

            dtb_src = tmp / "src_dtb"
            dtb_src.mkdir()
            (dtb_src / "dtb").write_bytes(FAKE_DTB)

            mods_7z = tmp / "_modules_hyperos.7z"
            dtb_7z = tmp / "_dtb.7z"
            subprocess.run([seven_zip, "a", "-t7z", "-bd", str(mods_7z), "./*"], cwd=mods_src, check=True, capture_output=True)
            subprocess.run([seven_zip, "a", "-t7z", "-bd", str(dtb_7z), "./*"], cwd=dtb_src, check=True, capture_output=True)

            release_zip = tmp / "Melt-real.zip"
            _write_zip(
                release_zip,
                {
                    "_modules_hyperos.7z": mods_7z.read_bytes(),
                    "_dtb.7z": dtb_7z.read_bytes(),
                },
            )
            ak3 = tmp / "pzqqt-ak3"
            dist = tmp / "dist"
            _make_ak3_checkout(ak3)
            symvers = _make_dist_dir(dist, include_susfs=True)

            result = prep.prepare_marble_melt(release_zip, ak3, dist, symvers, seven_zip_bin=seven_zip)
            self.assertEqual(result["modules"]["vendor_boot_ko"], 1)
            self.assertEqual(result["modules"]["vendor_dlkm_ko"], 1)
            self.assertEqual((ak3 / "_dtb" / "dtb").read_bytes(), FAKE_DTB)

    def test_resolve_release_zip_url_supports_auto_and_skips_drafts(self) -> None:
        expected = "https://github.com/Pzqqt/android_kernel_xiaomi_marble/releases/download/v1/Melt-marble-20261201-multi.zip"

        def fake_fetch(_repo: str) -> list[dict]:
            return [
                {
                    "draft": True,
                    "assets": [
                        {
                            "name": "Melt-marble-draft.zip",
                            "browser_download_url": "https://github.com/Pzqqt/android_kernel_xiaomi_marble/releases/download/draft/Melt-marble-draft.zip",
                        }
                    ],
                },
                {
                    "draft": False,
                    "assets": [
                        {"name": "Bouquet-Kernel-20261201.zip", "browser_download_url": "https://github.com/example/b.zip"},
                        {"name": "Melt-marble-20261201-multi.zip", "browser_download_url": expected},
                    ],
                },
            ]

        self.assertEqual(prep.resolve_release_zip_url("auto", fetcher=fake_fetch), expected)
        self.assertEqual(prep.resolve_release_zip_url("AUTO", fetcher=fake_fetch), expected)
        self.assertEqual(prep.resolve_release_zip_url(expected, fetcher=fake_fetch), expected)
        self.assertEqual(prep.resolve_release_zip_url("", fetcher=fake_fetch), "")
        for off_val in ("none", "OFF"):
            self.assertEqual(prep.resolve_release_zip_url(off_val, fetcher=fake_fetch), "")
        with self.assertRaises(prep.PrepareError):
            prep.resolve_release_zip_url("osm0sis", fetcher=fake_fetch)

        with self.assertRaises(prep.PrepareError):
            prep.resolve_release_zip_url("auto", fetcher=lambda _repo: [{"draft": False, "assets": []}])

    def test_resolve_release_zip_url_prefers_own_repo_melt_seed_and_glow_zip_with_fallback(self) -> None:
        own_seed = "https://github.com/tekocheng/kernel-builder/releases/download/melt-seed/Glow-marble-20261209.zip"
        upstream = "https://github.com/Pzqqt/android_kernel_xiaomi_marble/releases/download/v1/Melt-marble-20261201-multi.zip"

        def fetch_seed_and_regular(repo: str) -> list[dict]:
            if repo == "tekocheng/kernel-builder":
                return [
                    {
                        "tag_name": "marble-r10",
                        "draft": False,
                        "assets": [
                            {"name": "Melt-marble-older.zip", "browser_download_url": "https://github.com/tekocheng/kernel-builder/releases/download/marble-r10/Melt-marble-older.zip"}
                        ],
                    },
                    {
                        "tag_name": "melt-seed",
                        "draft": False,
                        "assets": [
                            {"name": "Glow-marble-20261209.zip", "browser_download_url": own_seed}
                        ],
                    },
                ]
            return [{"tag_name": "v1", "draft": False, "assets": [{"name": "Melt-marble-20261201-multi.zip", "browser_download_url": upstream}]}]

        resolved = prep.resolve_release_zip_url(
            "auto",
            repos=["tekocheng/kernel-builder", "Pzqqt/android_kernel_xiaomi_marble"],
            seed_tag="melt-seed",
            allow_missing=True,
            fetcher=fetch_seed_and_regular,
        )
        self.assertEqual(resolved, own_seed)

        # When own repo has no releases, falls back cleanly to upstream Pzqqt
        def fetch_empty_own(repo: str) -> list[dict]:
            if repo == "tekocheng/kernel-builder":
                return []
            return [{"tag_name": "v1", "draft": False, "assets": [{"name": "Glow-marble-v2.zip", "browser_download_url": upstream}]}]

        self.assertEqual(
            prep.resolve_release_zip_url(
                "auto",
                repos=["tekocheng/kernel-builder", "Pzqqt/android_kernel_xiaomi_marble"],
                allow_missing=True,
                fetcher=fetch_empty_own,
            ),
            upstream,
        )

        # When neither repo has a matching release and allow_missing=True, returns "" without error
        self.assertEqual(
            prep.resolve_release_zip_url(
                "auto",
                repos=["tekocheng/kernel-builder", "Pzqqt/android_kernel_xiaomi_marble"],
                allow_missing=True,
                fetcher=lambda _repo: [],
            ),
            "",
        )

    def test_resolve_release_zip_url_finds_old_melt_seed_via_direct_tag_lookup(self) -> None:
        seed_url = "https://github.com/tekocheng/kernel-builder/releases/download/melt-seed/Glow-Kernel-v5.3.zip"
        list_calls: list[str] = []

        def fake_tag_fetch(repo: str, tag: str) -> dict | None:
            if repo == "tekocheng/kernel-builder" and tag == "melt-seed":
                return {
                    "tag_name": "melt-seed",
                    "draft": False,
                    "assets": [{"name": "Glow-Kernel-v5.3.zip", "browser_download_url": seed_url}],
                }
            return None

        def fake_list_fetch(repo: str) -> list[dict]:
            list_calls.append(repo)
            # Simulate >50 newer non-Melt releases pushing melt-seed off page 1
            return [{"tag_name": f"marble-r{i}", "draft": False, "assets": []} for i in range(60)]

        resolved = prep.resolve_release_zip_url(
            "auto",
            repos=["tekocheng/kernel-builder", "Pzqqt/android_kernel_xiaomi_marble"],
            seed_tag="melt-seed",
            allow_missing=True,
            fetcher=fake_list_fetch,
            tag_fetcher=fake_tag_fetch,
        )
        self.assertEqual(resolved, seed_url)
        self.assertEqual(list_calls, [], "Direct tag hit should skip scanning paginated releases")

        # Also verify gh_http.fetch_github_release_by_tag handles 200 and 404 cleanly
        import io
        import json
        import urllib.error
        from scripts import gh_http

        def mock_getter(url: str, headers: dict[str, str] | None = None) -> bytes:
            if url.endswith("/releases/tags/melt-seed"):
                return json.dumps({"tag_name": "melt-seed", "assets": []}).encode("utf-8")
            raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=io.BytesIO(b"{}"))

        found = gh_http.fetch_github_release_by_tag("tekocheng/kernel-builder", "melt-seed", getter=mock_getter)
        self.assertIsNotNone(found)
        self.assertEqual(found["tag_name"], "melt-seed")
        self.assertIsNone(gh_http.fetch_github_release_by_tag("tekocheng/kernel-builder", "missing-tag", getter=mock_getter))

    def test_resolve_release_zip_url_seed_only_requires_melt_seed_tag(self) -> None:
        seed_url = "https://github.com/tekocheng/kernel-builder/releases/download/melt-seed/any-uploaded-seed.zip"
        other_url = "https://github.com/tekocheng/kernel-builder/releases/download/marble-melt-r1/Glow-Kernel-r1.zip"

        # Succeeds via direct tag lookup when melt-seed has any .zip asset
        resolved_direct = prep.resolve_release_zip_url(
            "auto",
            repos=["tekocheng/kernel-builder"],
            seed_tag="melt-seed",
            seed_only=True,
            fetcher=lambda _repo: [],
            tag_fetcher=lambda repo, tag: (
                {
                    "tag_name": "melt-seed",
                    "draft": False,
                    "assets": [{"name": "any-uploaded-seed.zip", "browser_download_url": seed_url}],
                }
                if repo == "tekocheng/kernel-builder" and tag == "melt-seed"
                else None
            ),
        )
        self.assertEqual(resolved_direct, seed_url)

        # Succeeds via paginated list scan when using list fetcher directly
        resolved_list = prep.resolve_release_zip_url(
            "auto",
            repos=["tekocheng/kernel-builder"],
            seed_tag="melt-seed",
            seed_only=True,
            fetcher=lambda _repo: [
                {
                    "tag_name": "marble-melt-r1",
                    "draft": False,
                    "assets": [{"name": "Glow-Kernel-r1.zip", "browser_download_url": other_url}],
                },
                {
                    "tag_name": "melt-seed",
                    "draft": False,
                    "assets": [{"name": "any-uploaded-seed.zip", "browser_download_url": seed_url}],
                },
            ],
        )
        self.assertEqual(resolved_list, seed_url)

        # Direct tag miss skips paginated list scan and fails fast in seed_only mode
        list_calls: list[str] = []
        with self.assertRaisesRegex(prep.PrepareError, "melt-seed"):
            prep.resolve_release_zip_url(
                "auto",
                repos=["tekocheng/kernel-builder"],
                seed_tag="melt-seed",
                seed_only=True,
                fetcher=lambda repo: (list_calls.append(repo), [])[1],
                tag_fetcher=lambda _repo, _tag: None,
            )
        self.assertEqual(list_calls, [])

        # Ignores non-melt-seed releases even when they contain Melt/Glow ZIPs and fails fast
        with self.assertRaisesRegex(prep.PrepareError, "melt-seed"):
            prep.resolve_release_zip_url(
                "auto",
                repos=["tekocheng/kernel-builder"],
                seed_tag="melt-seed",
                seed_only=True,
                fetcher=lambda _repo: [
                    {
                        "tag_name": "marble-melt-r1",
                        "draft": False,
                        "assets": [{"name": "Glow-Kernel-r1.zip", "browser_download_url": other_url}],
                    }
                ],
            )


if __name__ == "__main__":
    unittest.main()
