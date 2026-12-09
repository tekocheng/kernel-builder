import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.helpers import read_build_sources

ROOT = Path(__file__).resolve().parents[1]
BUILD = read_build_sources()
# audit_zip is a plain function, so it can be run on its own with stand-ins for die and log.
FUNCTION = BUILD[BUILD.index("audit_zip() {"):BUILD.index("package_zip() {")]

BASE = [
    "anykernel.sh",
    "META-INF/com/google/android/update-binary",
    "META-INF/com/google/android/updater-script",
    "tools/ak3-core.sh",
    "tools/busybox",
    "tools/magiskboot",
    "Image",
]
MENU = ["bs_patches/managers.txt", "bs_patches/sha1.env", "tools/hpatchz", "tools/keycheck", "bs_patches/kernelsu.p"]


def make_zip(path: Path, entries: list[str], managers: str = "kernelsu;KernelSU;abc;-\n") -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for entry in entries:
            archive.writestr(entry, managers if entry == "bs_patches/managers.txt" else "x")
    return path


def audit(zip_path: Path, kind: str = "plain") -> subprocess.CompletedProcess:
    script = f'die() {{ echo "DIE: $*" >&2; exit 1; }}\nlog() {{ :; }}\n{FUNCTION}\naudit_zip "{zip_path}" {kind}\n'
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True)


@unittest.skipUnless(shutil.which("unzip"), "unzip is not installed")
class ZipAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_a_complete_zip_passes(self) -> None:
        self.assertEqual(audit(make_zip(self.dir / "a.zip", BASE)).returncode, 0)

    def test_a_compressed_image_name_is_accepted(self) -> None:
        entries = [e for e in BASE if e != "Image"] + ["Image.gz-dtb"]
        self.assertEqual(audit(make_zip(self.dir / "a.zip", entries)).returncode, 0)

    def test_a_missing_ak3_tool_is_reported(self) -> None:
        result = audit(make_zip(self.dir / "a.zip", [e for e in BASE if e != "tools/magiskboot"]))
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing tools/magiskboot", result.stderr)

    def test_a_zip_without_an_image_fails(self) -> None:
        result = audit(make_zip(self.dir / "a.zip", [e for e in BASE if e != "Image"]))
        self.assertEqual(result.returncode, 1)
        self.assertIn("no kernel image", result.stderr)

    def test_a_cut_off_zip_fails_the_integrity_test(self) -> None:
        path = make_zip(self.dir / "a.zip", BASE)
        path.write_bytes(path.read_bytes()[:-30])
        result = audit(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("failed unzip -t", result.stderr)

    def test_a_missing_file_fails(self) -> None:
        self.assertEqual(audit(self.dir / "nope.zip").returncode, 1)

    def test_a_menu_zip_with_its_diffs_passes(self) -> None:
        self.assertEqual(audit(make_zip(self.dir / "m.zip", BASE + MENU), "menu").returncode, 0)

    def test_a_menu_zip_missing_a_diff_fails(self) -> None:
        result = audit(make_zip(self.dir / "m.zip", BASE + [e for e in MENU if e != "bs_patches/kernelsu.p"]), "menu")
        self.assertEqual(result.returncode, 1)
        self.assertIn("bs_patches/kernelsu.p", result.stderr)

    def test_a_susfs_diff_is_required_when_the_manager_lists_one(self) -> None:
        zip_path = make_zip(self.dir / "m.zip", BASE + MENU, managers="kernelsu;KernelSU;abc;def\n")
        result = audit(zip_path, "menu")
        self.assertEqual(result.returncode, 1)
        self.assertIn("bs_patches/kernelsu-susfs.p", result.stderr)
        zip_path = make_zip(self.dir / "m2.zip", BASE + MENU + ["bs_patches/kernelsu-susfs.p"], managers="kernelsu;KernelSU;abc;def\n")
        self.assertEqual(audit(zip_path, "menu").returncode, 0)


if __name__ == "__main__":
    unittest.main()
