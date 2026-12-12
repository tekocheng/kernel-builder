"""Unit tests for scripts/autofix_build.py (Kconfig dependency and compile/ccache auto-healer)."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import autofix_build as afb  # noqa: E402


def _make_fake_scripts_config(kernel_dir: Path) -> Path:
    """Create a minimal executable scripts/config stub supporting --file, -e, -m, -d."""
    sc = kernel_dir / "scripts" / "config"
    sc.parent.mkdir(parents=True, exist_ok=True)
    sc.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "from pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "cfg_path = None\n"
        "ops = []\n"
        "i = 0\n"
        "while i < len(args):\n"
        "    if args[i] == '--file':\n"
        "        cfg_path = Path(args[i + 1]); i += 2\n"
        "    elif args[i] in ('-e', '-m', '-d'):\n"
        "        ops.append((args[i], args[i + 1])); i += 2\n"
        "    else:\n"
        "        i += 1\n"
        "lines = cfg_path.read_text(encoding='utf-8').splitlines()\n"
        "kv = {}\n"
        "for ln in lines:\n"
        "    if ln.startswith('CONFIG_') and '=' in ln:\n"
        "        k, v = ln.split('=', 1); kv[k] = v\n"
        "    elif ln.startswith('# CONFIG_') and ln.endswith(' is not set'):\n"
        "        kv[ln.split()[1]] = 'n'\n"
        "for op, sym in ops:\n"
        "    key = sym if sym.startswith('CONFIG_') else f'CONFIG_{sym}'\n"
        "    kv[key] = 'y' if op == '-e' else ('m' if op == '-m' else 'n')\n"
        "out = [f'# {k} is not set' if v == 'n' else f'{k}={v}' for k, v in sorted(kv.items())]\n"
        "cfg_path.write_text('\\n'.join(out) + '\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    sc.chmod(sc.stat().st_mode | stat.S_IXUSR)
    return sc


class AutofixKconfigTests(unittest.TestCase):
    def test_heals_missing_safe_prerequisite_for_extra_kconfig_bbr(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = root / "kernel"
            _make_fake_scripts_config(kdir)
            cfg = kdir / "out" / ".config"
            cfg.parent.mkdir(parents=True, exist_ok=True)
            cfg.write_text(
                "# CONFIG_TCP_CONG_ADVANCED is not set\n"
                "# CONFIG_TCP_CONG_BBR is not set\n",
                encoding="utf-8",
            )
            report = root / "autofix-report.txt"
            res = afb.heal_kconfig(
                kernel_dir=kdir,
                config_file=cfg,
                required_specs=[],
                extra_kconfig="CONFIG_TCP_CONG_BBR=y",
                report_out=report,
            )
            self.assertTrue(res["healed"], res)
            self.assertIn("TCP_CONG_ADVANCED", res["enabled_prereqs"])
            cfg_txt = cfg.read_text(encoding="utf-8")
            self.assertIn("CONFIG_TCP_CONG_ADVANCED=y", cfg_txt)
            self.assertIn("CONFIG_TCP_CONG_BBR=y", cfg_txt)
            self.assertIn("Kconfig auto-heal:", report.read_text(encoding="utf-8"))

    def test_heals_from_live_kconfig_depends_on_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = root / "kernel"
            _make_fake_scripts_config(kdir)
            (kdir / "drivers" / "kernelsu").mkdir(parents=True)
            (kdir / "drivers" / "kernelsu" / "Kconfig").write_text(
                "config KSU\n"
                "\ttristate \"KernelSU\"\n"
                "\tdepends on KPROBES && OVERLAY_FS\n",
                encoding="utf-8",
            )
            cfg = kdir / "out" / ".config"
            cfg.parent.mkdir(parents=True, exist_ok=True)
            cfg.write_text(
                "# CONFIG_KPROBES is not set\n"
                "# CONFIG_OVERLAY_FS is not set\n"
                "# CONFIG_KSU is not set\n",
                encoding="utf-8",
            )
            res = afb.heal_kconfig(
                kernel_dir=kdir,
                config_file=cfg,
                required_specs=["KSU=y|m"],
            )
            self.assertTrue(res["healed"], res)
            self.assertIn("KPROBES", res["enabled_prereqs"])
            self.assertIn("OVERLAY_FS", res["enabled_prereqs"])
            self.assertIn("CONFIG_KSU=y", cfg.read_text(encoding="utf-8"))

    def test_refuses_to_enable_non_whitelisted_arch_prerequisite(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = root / "kernel"
            _make_fake_scripts_config(kdir)
            (kdir / "fs").mkdir(parents=True)
            (kdir / "fs" / "Kconfig").write_text(
                "config CUSTOM_ARCH_FEAT\n"
                "\tbool \"Arch feat\"\n"
                "\tdepends on HAVE_EXOTIC_ARCH_SUPPORT\n",
                encoding="utf-8",
            )
            cfg = kdir / "out" / ".config"
            cfg.parent.mkdir(parents=True, exist_ok=True)
            orig = "# CONFIG_HAVE_EXOTIC_ARCH_SUPPORT is not set\n# CONFIG_CUSTOM_ARCH_FEAT is not set\n"
            cfg.write_text(orig, encoding="utf-8")
            res = afb.heal_kconfig(
                kernel_dir=kdir,
                config_file=cfg,
                required_specs=["CUSTOM_ARCH_FEAT=y"],
            )
            self.assertFalse(res["healed"])
            self.assertEqual(res["enabled_prereqs"], [])
            self.assertTrue(any("HAVE_EXOTIC_ARCH_SUPPORT" in d for d in res["diagnostics"]))
            self.assertEqual(cfg.read_text(encoding="utf-8"), orig)

    def test_noop_when_all_required_symbols_already_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = root / "kernel"
            cfg = kdir / "out" / ".config"
            cfg.parent.mkdir(parents=True, exist_ok=True)
            cfg.write_text("CONFIG_KSU=y\nCONFIG_KSU_SUSFS=y\n", encoding="utf-8")
            res = afb.heal_kconfig(
                kernel_dir=kdir,
                config_file=cfg,
                required_specs=["KSU=y|m", "KSU_SUSFS=y"],
            )
            self.assertFalse(res["healed"])
            self.assertEqual(res["dropped"], [])


class AutofixCompileTests(unittest.TestCase):
    def test_retries_on_allowlisted_clang_werror_warnings_only(self) -> None:
        log = (
            "  CC      fs/susfs.o\n"
            "fs/susfs.c:88:12: error: unused function 'susfs_helper' [-Werror,-Wunused-function]\n"
            "fs/susfs.c:120:1: error: stack frame size (2096) exceeds limit (2048) [-Werror,-Wframe-larger-than=]\n"
            "2 errors generated.\n"
            "make[2]: *** [scripts/Makefile.build:280: fs/susfs.o] Error 1\n"
        )
        res = afb.diagnose_compile_log(log, current_jobs=4)
        self.assertTrue(res["should_retry"])
        self.assertEqual(res["kcflags"], "-Wno-error=unused-function -Wno-error=frame-larger-than")
        self.assertFalse(res["clear_cache"])
        self.assertFalse(res["reduce_jobs"])

    def test_refuses_werror_retry_when_real_c_error_also_present(self) -> None:
        log = (
            "fs/susfs.c:88:12: error: unused function 'susfs_helper' [-Werror,-Wunused-function]\n"
            "fs/susfs.c:95:5: error: use of undeclared identifier 'missing_var'\n"
            "2 errors generated.\n"
        )
        res = afb.diagnose_compile_log(log, current_jobs=4)
        self.assertFalse(res["should_retry"])
        self.assertEqual(res["kcflags"], "")

    def test_refuses_non_allowlisted_dangerous_warning(self) -> None:
        log = (
            "fs/susfs.c:42:9: error: implicit declaration of function 'foo' [-Werror,-Wimplicit-function-declaration]\n"
            "1 error generated.\n"
        )
        res = afb.diagnose_compile_log(log, current_jobs=4)
        self.assertFalse(res["should_retry"])

    def test_detects_corrupt_bitcode_and_requests_cache_clear(self) -> None:
        log = (
            "  LTO     vmlinux.o\n"
            "ld.lld: error: fs/namei.o: Invalid bitcode signature\n"
            "make[1]: *** [Makefile:1200: vmlinux] Error 1\n"
        )
        res = afb.diagnose_compile_log(log, current_jobs=4)
        self.assertTrue(res["should_retry"])
        self.assertTrue(res["clear_cache"])
        self.assertEqual(res["kcflags"], "")

    def test_detects_oom_kill_and_halves_jobs(self) -> None:
        log = (
            "clang-19: error: unable to execute command: Killed\n"
            "clang-19: error: linker command failed due to signal\n"
        )
        res = afb.diagnose_compile_log(log, current_jobs=4)
        self.assertTrue(res["should_retry"])
        self.assertTrue(res["reduce_jobs"])
        self.assertEqual(res["retry_jobs"], 2)

    def test_cli_writes_shell_env_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            log_file = root / "make-output.log"
            log_file.write_text(
                "fs/susfs.c:10:1: error: unused variable 'x' [-Werror,-Wunused-variable]\n",
                encoding="utf-8",
            )
            env_out = root / "heal.env"
            rep_out = root / "autofix-report.txt"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "autofix_build.py"),
                    "diagnose-compile",
                    "--log",
                    str(log_file),
                    "--current-jobs",
                    "4",
                    "--env-out",
                    str(env_out),
                    "--report-out",
                    str(rep_out),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            env_txt = env_out.read_text(encoding="utf-8")
            self.assertIn("AUTOFIX_SHOULD_RETRY=true", env_txt)
            self.assertIn("-Wno-error=unused-variable", env_txt)
            self.assertIn("Compile auto-heal (1x retry):", rep_out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
