import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.helpers import read_build_sources

ROOT = Path(__file__).resolve().parents[1]
BUILD = read_build_sources()


def extract_function(name: str) -> str:
    match = re.search(rf"(?ms)^{name}\(\) \{{.*?^\}}\n", BUILD)
    assert match, f"{name}() not found in build.sh"
    return match.group(0)


HELPERS = (
    extract_function("setlocalversion_uses_scmversion")
    + "\n"
    + extract_function("gki_kleaf_prefix")
    + "\n"
    + extract_function("configure_uname_suffix")
)

SETLOCALVERSION_5_10 = """#!/bin/sh
if test -e .scmversion; then
  cat .scmversion
  exit 0
fi
echo "-dirty"
"""

# Mirrors Linux 6.3+ / 6.6 scripts/setlocalversion release-string assembly
SETLOCALVERSION_6_6 = """#!/bin/sh
config_localversion=$(sed -n 's/^CONFIG_LOCALVERSION=\\(.*\\)$/\\1/p' include/config/auto.conf)
if grep -q "^CONFIG_LOCALVERSION_AUTO=y$" include/config/auto.conf; then
  scm_version="-gdirtysource-dirty"
elif [ "${LOCALVERSION+set}" != "set" ]; then
  scm_version="+"
fi
echo "${KERNELVERSION}${config_localversion}${LOCALVERSION}${scm_version}"
"""

MOCK_SCRIPTS_CONFIG = """#!/usr/bin/env bash
set -euo pipefail
file=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --file) file="$2"; shift 2 ;;
    -e)
      sym="CONFIG_$2"
      sed -i "/^${sym}=/d;/^# ${sym} is not set$/d" "$file"
      echo "${sym}=y" >> "$file"
      shift 2
      ;;
    -d)
      sym="CONFIG_$2"
      sed -i "/^${sym}=/d;/^# ${sym} is not set$/d" "$file"
      echo "# ${sym} is not set" >> "$file"
      shift 2
      ;;
    --set-str)
      sym="CONFIG_$2"
      val="$3"
      sed -i "/^${sym}=/d;/^# ${sym} is not set$/d" "$file"
      echo "${sym}=${val}" >> "$file"
      shift 3
      ;;
    *) shift ;;
  esac
done
"""


@unittest.skipUnless(shutil.which("git"), "needs git")
class UnameSuffixTests(unittest.TestCase):
    def _run_configure(
        self,
        setlocalversion_body: str,
        uname_hash: str,
        uname_run_id: str,
        github_run_id: str = "987654",
        github_run_number: str = "42",
        build_date: str = "20261209",
        aospa_suffix: str = "",
        build_config_common: str = "",
        kernel_name: str = "",
        initial_localversion: str = "-4k",
    ) -> tuple[str, str, str, bool, bool]:
        with tempfile.TemporaryDirectory() as d:
            kdir = Path(d) / "kernel"
            out = kdir / "out"
            (kdir / "scripts").mkdir(parents=True)
            out.mkdir(parents=True)

            if build_config_common:
                (kdir / "build.config.common").write_text(build_config_common, encoding="utf-8")

            slv = kdir / "scripts" / "setlocalversion"
            slv.write_text(setlocalversion_body, encoding="utf-8")
            slv.chmod(0o755)

            cfg = kdir / "scripts" / "config"
            cfg.write_text(MOCK_SCRIPTS_CONFIG, encoding="utf-8")
            cfg.chmod(0o755)

            subprocess.run(["git", "init", "-q"], cwd=kdir, check=True)
            (kdir / "README").write_text("base\n", encoding="utf-8")
            subprocess.run(["git", "add", "README"], cwd=kdir, check=True)
            subprocess.run(
                ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base"],
                cwd=kdir,
                check=True,
            )
            sha12 = subprocess.check_output(
                ["git", "rev-parse", "--short=12", "HEAD"], cwd=kdir, text=True
            ).strip()

            # Simulate Linux 6.6 defconfig enabling LOCALVERSION_AUTO=y and dirty tree
            (out / ".config").write_text(
                f"CONFIG_LOCALVERSION={initial_localversion}\nCONFIG_LOCALVERSION_AUTO=y\n", encoding="utf-8"
            )
            (kdir / ".scmversion").write_text("stale", encoding="utf-8")
            (out / ".scmversion").write_text("stale", encoding="utf-8")

            script = f"""set -euo pipefail
log() {{ :; }}
KERNEL_DIR="{kdir}"
KERNEL_NAME="{kernel_name}"
UNAME_HASH="{uname_hash}"
UNAME_RUN_ID="{uname_run_id}"
GITHUB_RUN_ID="{github_run_id}"
GITHUB_RUN_NUMBER="{github_run_number}"
BUILD_DATE="{build_date}"
UNAME_SCM_SUFFIX=""
UNAME_LOCALVERSION_SET="false"
{HELPERS}
configure_uname_suffix "{out}" "{aospa_suffix}"
mkdir -p "{out}/include/config"
cp "{out}/.config" "{out}/include/config/auto.conf"
if [[ "${{UNAME_LOCALVERSION_SET}}" == "true" ]]; then
  export LOCALVERSION="${{UNAME_SCM_SUFFIX}}"
else
  unset LOCALVERSION
fi
KERNELVERSION="6.6.144"
export KERNELVERSION
rel="$(cd "{out}" && "{slv}" "{kdir}")"
printf '%s\\n%s\\n%s\\n' "${{UNAME_SCM_SUFFIX}}" "${{UNAME_LOCALVERSION_SET}}" "${{rel}}"
"""
            res = subprocess.run(["bash", "-c", script], check=True, capture_output=True, text=True)
            lines = res.stdout.splitlines()
            scm, lv_set, rel = lines[0], lines[1], lines[2]
            return (
                sha12,
                scm,
                rel,
                (kdir / ".scmversion").exists(),
                lv_set == "true",
            )

    def test_evolutionx_gki_6_6_matches_official_kleaf_uname_automatically(self) -> None:
        evox_cfg = "KMI_GENERATION=8\nBRANCH=android15-6.6\n"
        sha12, scm, rel, has_scm_file, lv_set = self._run_configure(
            SETLOCALVERSION_6_6,
            uname_hash="true",
            uname_run_id="auto",
            github_run_id="246810",
            build_config_common=evox_cfg,
        )
        self.assertTrue(lv_set)
        self.assertFalse(has_scm_file)
        self.assertEqual(scm, f"-android15-8-g{sha12}-4k")
        self.assertEqual(rel, f"6.6.144-android15-8-g{sha12}-4k")

        # Explicit custom uname_run_id still appears before -4k
        sha_custom, _, rel_custom, _, _ = self._run_configure(
            SETLOCALVERSION_6_6,
            uname_hash="true",
            uname_run_id="r35",
            build_config_common=evox_cfg,
        )
        self.assertEqual(rel_custom, f"6.6.144-android15-8-g{sha_custom}-r35-4k")

        # Explicit ab, dirty, run, and date presets on Evolution X GKI 6.6
        sha_ab, _, rel_ab, _, _ = self._run_configure(
            SETLOCALVERSION_6_6,
            uname_hash="true",
            uname_run_id="ab",
            github_run_id="246810",
            build_config_common=evox_cfg,
        )
        self.assertEqual(rel_ab, f"6.6.144-android15-8-g{sha_ab}-ab246810-4k")

        sha_dirty, _, rel_dirty, _, _ = self._run_configure(
            SETLOCALVERSION_6_6,
            uname_hash="true",
            uname_run_id="dirty",
            build_config_common=evox_cfg,
        )
        self.assertEqual(rel_dirty, f"6.6.144-android15-8-g{sha_dirty}-4k-dirty")

        sha_run, _, rel_run, _, _ = self._run_configure(
            SETLOCALVERSION_6_6,
            uname_hash="true",
            uname_run_id="run",
            github_run_number="19",
            build_config_common=evox_cfg,
        )
        self.assertEqual(rel_run, f"6.6.144-android15-8-g{sha_run}-r19-4k")

        sha_date, _, rel_date, _, _ = self._run_configure(
            SETLOCALVERSION_6_6,
            uname_hash="true",
            uname_run_id="date",
            build_date="20261209",
            build_config_common=evox_cfg,
        )
        self.assertEqual(rel_date, f"6.6.144-android15-8-g{sha_date}-20261209-4k")

        # Both hash and run_id off still produces -android15-8-4k without "+" or "-dirty"
        _, _, rel_clean, _, _ = self._run_configure(
            SETLOCALVERSION_6_6,
            uname_hash="false",
            uname_run_id="off",
            build_config_common=evox_cfg,
        )
        self.assertEqual(rel_clean, "6.6.144-android15-8-4k")

    def test_linux_6_6_moves_4k_suffix_to_end_and_never_appends_dirty(self) -> None:
        sha12, scm, rel, has_scm_file, lv_set = self._run_configure(
            SETLOCALVERSION_6_6, uname_hash="true", uname_run_id="auto", github_run_id="246810"
        )
        self.assertTrue(lv_set)
        self.assertFalse(has_scm_file)
        self.assertEqual(scm, f"-g{sha12}-ab246810-4k")
        self.assertEqual(rel, f"6.6.144-g{sha12}-ab246810-4k")
        self.assertNotIn("dirty", rel)

    def test_linux_6_6_off_hash_and_off_run_id_suppresses_plus_and_dirty(self) -> None:
        _, scm, rel, has_scm_file, lv_set = self._run_configure(
            SETLOCALVERSION_6_6, uname_hash="false", uname_run_id="off"
        )
        self.assertTrue(lv_set)
        self.assertFalse(has_scm_file)
        self.assertEqual(scm, "-4k")
        self.assertEqual(rel, "6.6.144-4k")

    def test_linux_6_6_custom_run_id_only(self) -> None:
        _, scm, rel, _, lv_set = self._run_configure(
            SETLOCALVERSION_6_6, uname_hash="false", uname_run_id="r77"
        )
        self.assertTrue(lv_set)
        self.assertEqual(scm, "-r77-4k")
        self.assertEqual(rel, "6.6.144-r77-4k")

    def test_linux_6_6_respects_explicit_kernel_name(self) -> None:
        evox_cfg = "KMI_GENERATION=8\nBRANCH=android15-6.6\n"
        sha12, scm, rel, _, lv_set = self._run_configure(
            SETLOCALVERSION_6_6,
            uname_hash="true",
            uname_run_id="off",
            build_config_common=evox_cfg,
            kernel_name="MyEvox",
            initial_localversion="-MyEvox",
        )
        self.assertTrue(lv_set)
        self.assertEqual(scm, f"-g{sha12}")
        self.assertEqual(rel, f"6.6.144-MyEvox-g{sha12}")

    def test_linux_5_10_keeps_scmversion_behavior(self) -> None:
        sha12, scm, rel, has_scm_file, lv_set = self._run_configure(
            SETLOCALVERSION_5_10, uname_hash="true", uname_run_id="auto", github_run_id="13579"
        )
        self.assertFalse(lv_set)
        self.assertTrue(has_scm_file)
        self.assertEqual(scm, f"-g{sha12}-ab13579")
        self.assertEqual(rel, f"-g{sha12}-ab13579")

        sha_dirty, _, rel_dirty, _, _ = self._run_configure(
            SETLOCALVERSION_5_10, uname_hash="true", uname_run_id="dirty"
        )
        self.assertEqual(rel_dirty, f"-g{sha_dirty}-dirty")

        sha_run, _, rel_run, _, _ = self._run_configure(
            SETLOCALVERSION_5_10, uname_hash="true", uname_run_id="run", github_run_number="8"
        )
        self.assertEqual(rel_run, f"-g{sha_run}-r8")

        sha_date, _, rel_date, _, _ = self._run_configure(
            SETLOCALVERSION_5_10, uname_hash="true", uname_run_id="date", build_date="20261209"
        )
        self.assertEqual(rel_date, f"-g{sha_date}-20261209")

    def test_aospa_style_uname_hash_toggle_on_linux_5_10_and_6_6(self) -> None:
        # Mirror AOSPA Linux 5.10 scripts/setlocalversion full release assembly:
        # reads CONFIG_LOCALVERSION, checks .scmversion (even if empty), and falls back to "+" / "-dirty".
        setlocalversion_5_10_full = """#!/bin/sh
config_localversion=$(sed -n 's/^CONFIG_LOCALVERSION=\\(.*\\)$/\\1/p' include/config/auto.conf)
scm_ver() {
  if test -e "$1/.scmversion"; then
    cat "$1/.scmversion"
    return
  fi
  if test "$2" = "--short"; then
    echo "+"
    return
  fi
  echo "-gdirty-dirty"
}
res="${config_localversion}${LOCALVERSION}"
if grep -q "^CONFIG_LOCALVERSION_AUTO=y$" include/config/auto.conf; then
  res="${res}$(scm_ver "$1")"
elif test "${LOCALVERSION+set}" != "set"; then
  s=$(scm_ver "$1" --short)
  res="${res}${s:++}"
fi
echo "5.10.272${res}"
"""
        aospa_suffix = "-4512be1ce8-ma71cee43-d3c821dc3"

        # Default ON: keeps full official AOSPA 3-repo hash suffix
        _, scm_on, rel_on, has_scm_on, lv_on = self._run_configure(
            setlocalversion_5_10_full,
            uname_hash="true",
            uname_run_id="auto",
            github_run_id="999999",
            aospa_suffix=aospa_suffix,
            kernel_name="calcite",
            initial_localversion="-calcite",
        )
        self.assertFalse(lv_on)
        self.assertTrue(has_scm_on)
        self.assertEqual(scm_on, aospa_suffix)
        self.assertEqual(rel_on, "5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3")

        # Toggled OFF: clean branch-only uname without AOSPA hash, -ab<run_id>, -dirty, or +
        _, scm_off, rel_off, has_scm_off, lv_off = self._run_configure(
            setlocalversion_5_10_full,
            uname_hash="false",
            uname_run_id="auto",
            github_run_id="999999",
            aospa_suffix=aospa_suffix,
            kernel_name="calcite",
            initial_localversion="-calcite",
        )
        self.assertFalse(lv_off)
        self.assertTrue(has_scm_off)
        self.assertEqual(scm_off, "")
        self.assertEqual(rel_off, "5.10.272-calcite")

        # Linux 6.3+ (no .scmversion) with AOSPA style and uname_hash=false also produces clean branch uname
        _, scm_66_off, rel_66_off, has_scm_66_off, lv_66_off = self._run_configure(
            SETLOCALVERSION_6_6,
            uname_hash="false",
            uname_run_id="auto",
            github_run_id="999999",
            aospa_suffix=aospa_suffix,
            kernel_name="calcite",
            initial_localversion="-calcite",
        )
        self.assertTrue(lv_66_off)
        self.assertFalse(has_scm_66_off)
        self.assertEqual(scm_66_off, "")
        self.assertEqual(rel_66_off, "6.6.144-calcite")


if __name__ == "__main__":
    unittest.main()
