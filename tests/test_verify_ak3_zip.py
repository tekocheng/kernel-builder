import gzip
import hashlib
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts import verify_ak3_zip

VALID_AK3_SH = """properties() { '
kernel.string=marble AOSPA KernelSU
do.devicecheck=1
device.name1=marble
device.name2=marblein
'; }
BLOCK=boot;
IS_SLOT_DEVICE=auto;
. tools/ak3-core.sh;
split_boot;
flash_boot;
"""

VALID_RESTORE_SH = """properties() { '
kernel.string=Restore Original Kernel (marble)
do.devicecheck=1
device.name1=marble
device.name2=marblein
'; }
BLOCK=boot;
IS_SLOT_DEVICE=auto;
. tools/ak3-core.sh;
split_boot;
flash_boot;
"""

VALID_NTSYNC_SH = """#!/system/bin/sh
# managed-by: kernel-builder-ntsync
chmod 0666 /dev/ntsync 2>/dev/null || true
"""


def make_arm64_image(size: int = 8192) -> bytes:
    # Deterministic high-entropy bytes so gzip output stays realistically sized.
    state = 0x12345678
    buf = bytearray(size)
    for i in range(size):
        state = (1103515245 * state + 12345) & 0x7FFFFFFF
        buf[i] = (state >> 16) & 0xFF
    if size >= 0x3C:
        buf[0x38:0x3C] = b"ARMd"
    return bytes(buf)


def make_gzip_arm64_image(append_dtb: bool = False) -> bytes:
    payload = gzip.compress(make_arm64_image(8192))
    if append_dtb:
        payload += b"\xd0\x0d\xfe\xed" + b"\x00" * 128
    return payload


def make_zip(path: Path, files: dict[str, bytes | str]) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content.encode("utf-8") if isinstance(content, str) else content)
    return path


def base_plain_files(image_name: str = "Image", image_bytes: bytes | None = None) -> dict[str, bytes | str]:
    return {
        "anykernel.sh": VALID_AK3_SH,
        "META-INF/com/google/android/update-binary": "#!/sbin/sh\n",
        "META-INF/com/google/android/updater-script": "#MAGISK\n",
        "tools/ak3-core.sh": "# core\n",
        "tools/busybox": b"\x7fELFbusybox",
        "tools/magiskboot": b"\x7fELFmagiskboot",
        image_name: image_bytes if image_bytes is not None else make_arm64_image(),
        "extras/restore/anykernel.sh": VALID_RESTORE_SH,
        "extras/restore/META-INF/com/google/android/update-binary": "#!/sbin/sh\n",
        "extras/restore/META-INF/com/google/android/updater-script": "#MAGISK\n",
    }


class VerifyAk3ZipTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_valid_plain_raw_and_gzip_dtb_zips_pass(self) -> None:
        cfg = self.dir / ".config"
        cfg.write_text("CONFIG_NTSYNC=y\nCONFIG_LRU_GEN=y\nCONFIG_TCP_CONG_BBR=y\n", encoding="utf-8")

        files = base_plain_files()
        files["extras/ntsync.sh"] = VALID_NTSYNC_SH
        files["extras/tweaks.env"] = "HAS_MGLRU=1\nHAS_BBR=1\nHAS_ZSTD=0\nHAS_LZ4=0\n"
        zp = make_zip(self.dir / "plain.zip", files)

        self.assertEqual(
            verify_ak3_zip.verify_zip(zp, kind="plain", config_file=cfg, post_boot_tweaks=True, expect_restore=True),
            [],
        )

        gz_files = base_plain_files("Image.gz-dtb", make_gzip_arm64_image(append_dtb=True))
        gz_files["extras/ntsync.sh"] = VALID_NTSYNC_SH
        gz_zp = make_zip(self.dir / "gz-dtb.zip", gz_files)
        self.assertEqual(
            verify_ak3_zip.verify_zip(gz_zp, kind="plain", config_file=cfg, post_boot_tweaks=False, expect_restore=True),
            [],
        )

    def test_rejects_corrupt_kernel_magic_and_undersized_image(self) -> None:
        bad_magic = make_zip(self.dir / "bad.zip", base_plain_files("Image", b"\x00" * 8192))
        errs = verify_ak3_zip.verify_zip(bad_magic, kind="plain")
        self.assertTrue(any("ARMd" in e for e in errs), errs)

        tiny = make_zip(self.dir / "tiny.zip", base_plain_files("Image", make_arm64_image(128)))
        errs_tiny = verify_ak3_zip.verify_zip(tiny, kind="plain")
        self.assertTrue(any("suspiciously small" in e for e in errs_tiny), errs_tiny)

    def test_rejects_unexpanded_placeholders_and_leaked_git(self) -> None:
        files = base_plain_files()
        files["anykernel.sh"] = VALID_AK3_SH.replace("marble AOSPA KernelSU", "__KERNEL_STRING__")
        files[".git/HEAD"] = "ref: refs/heads/main\n"
        zp = make_zip(self.dir / "leak.zip", files)
        errs = verify_ak3_zip.verify_zip(zp, kind="plain")
        self.assertTrue(any("__KERNEL_STRING__" in e for e in errs), errs)
        self.assertTrue(any(".git" in e for e in errs), errs)

    def test_menu_zip_validates_sha1_stock_and_patches(self) -> None:
        img = make_arm64_image()
        stock_sha = hashlib.sha1(img).hexdigest()
        ksu_sha = "1" * 40
        susfs_sha = "2" * 40

        files = base_plain_files("Image", img)
        files.update(
            {
                "tools/hpatchz": b"\x7fELFhpatchz",
                "tools/keycheck": b"\x7fELFkeycheck",
                "bs_patches/sha1.env": f'SHA1_STOCK="{stock_sha}"\n',
                "bs_patches/managers.txt": f"kernelsu;KernelSU;{ksu_sha};{susfs_sha}\n",
                "bs_patches/kernelsu.p": b"HDIFF13patchdata",
                "bs_patches/kernelsu-susfs.p": b"HDIFF13susfspatch",
            }
        )
        ok_zip = make_zip(self.dir / "menu-ok.zip", files)
        self.assertEqual(verify_ak3_zip.verify_zip(ok_zip, kind="menu", expect_restore=True), [])

        # Corrupt SHA1_STOCK mismatch
        files["bs_patches/sha1.env"] = f'SHA1_STOCK="{"f" * 40}"\n'
        bad_sha_zip = make_zip(self.dir / "menu-badsha.zip", files)
        errs = verify_ak3_zip.verify_zip(bad_sha_zip, kind="menu")
        self.assertTrue(any("SHA1_STOCK mismatch" in e for e in errs), errs)

    def test_extras_mismatch_against_config_is_caught(self) -> None:
        cfg_no_ntsync = self.dir / ".config"
        cfg_no_ntsync.write_text("# CONFIG_NTSYNC is not set\nCONFIG_LRU_GEN=y\n", encoding="utf-8")

        files = base_plain_files()
        files["extras/ntsync.sh"] = VALID_NTSYNC_SH
        files["extras/tweaks.env"] = "HAS_MGLRU=1\nHAS_BBR=0\nHAS_ZSTD=0\nHAS_LZ4=0\n"
        zp = make_zip(self.dir / "mismatch.zip", files)

        errs = verify_ak3_zip.verify_zip(zp, kind="plain", config_file=cfg_no_ntsync, post_boot_tweaks=False)
        self.assertTrue(any("extras/ntsync.sh" in e for e in errs), errs)
        self.assertTrue(any("extras/tweaks.env" in e for e in errs), errs)

    def test_pzqqt_7z_validation(self) -> None:
        sevenz = b"7z\xbc\xaf\x27\x1c" + b"\x00" * 5000
        files = {
            "anykernel.sh": VALID_AK3_SH,
            "META-INF/com/google/android/update-binary": "#!/sbin/sh\n",
            "META-INF/com/google/android/updater-script": "#MAGISK\n",
            "Image.7z": sevenz,
            "_modules_hyperos.7z": sevenz,
            "_dtb.7z": sevenz,
            "bs_patches/ksu.p": b"patch",
            "bs_patches/susfs.p": b"patch2",
        }
        zp = make_zip(self.dir / "melt.zip", files)
        self.assertEqual(
            verify_ak3_zip.verify_zip(
                zp,
                kind="pzqqt-7z",
                require_entries=["Image.7z", "_modules_hyperos.7z", "_dtb.7z", "bs_patches/ksu.p", "bs_patches/susfs.p"],
            ),
            [],
        )

        # Bad 7z magic fails
        files["Image.7z"] = b"NOT7Z!" + b"\x00" * 5000
        bad_zp = make_zip(self.dir / "melt-bad.zip", files)
        errs = verify_ak3_zip.verify_zip(bad_zp, kind="pzqqt-7z")
        self.assertTrue(any("7z magic" in e for e in errs), errs)

    def test_cli_exit_codes(self) -> None:
        zp = make_zip(self.dir / "cli.zip", base_plain_files())
        self.assertEqual(verify_ak3_zip.main([str(zp), "--kind", "plain", "--expect-restore"]), 0)
        self.assertEqual(verify_ak3_zip.main([str(self.dir / "missing.zip")]), 1)


if __name__ == "__main__":
    unittest.main()
