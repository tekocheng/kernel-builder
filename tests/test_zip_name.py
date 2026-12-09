from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

from tests.helpers import read_build_sources

ROOT = Path(__file__).resolve().parents[1]
BUILD = read_build_sources()


class ZipNameTests(unittest.TestCase):
    def names(self) -> list[str]:
        return re.findall(r'local name="(\$\{DEVICE\}[^"]*\.zip)"', BUILD)

    def test_both_zips_are_named_with_the_build_date(self) -> None:
        names = self.names()
        self.assertEqual(
            names,
            ["${DEVICE}-${SOURCE_KEY}-${MANAGER}-${BUILD_DATE}.zip", "${DEVICE}-${SOURCE_KEY}-multi-${BUILD_DATE}.zip"],
        )

    def test_names_have_no_susfs_nomount_or_run_number(self) -> None:
        for name in self.names():
            for part in ("susfs", "nm_tag", "nm-on", "nm-off", "run", "-r$"):
                self.assertNotIn(part, name)

    def test_the_date_is_yyyymmdd_and_can_be_set(self) -> None:
        line = next(l for l in BUILD.splitlines() if l.startswith("BUILD_DATE="))
        script = f'{line}\necho "${{BUILD_DATE}}"'
        shown = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout.strip()
        self.assertRegex(shown, r"^\d{8}$")
        fixed = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True, env={"BUILD_DATE": "20261206", "PATH": "/usr/bin:/bin"}).stdout.strip()
        self.assertEqual(fixed, "20261206")
        zone = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True, env={"BUILD_TZ": "Pacific/Kiritimati", "PATH": "/usr/bin:/bin"}).stdout.strip()
        self.assertRegex(zone, r"^\d{8}$")


if __name__ == "__main__":
    unittest.main()
