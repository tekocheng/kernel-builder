#!/usr/bin/env python3
"""Unit tests for scripts/apply_extra_kconfig.py and workflow/planner wiring."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import apply_extra_kconfig as ek  # noqa: E402


class ExtraKconfigTests(unittest.TestCase):
    def test_parses_presets_and_explicit_directives(self) -> None:
        directives = ek.parse_extra_kconfig('bbr, ntfs3, CONFIG_FOO=y CONFIG_BAR=n CONFIG_NUM=42 CONFIG_HEX=0x10 CONFIG_STR="hello world"')
        mapping = dict(directives)
        self.assertEqual(mapping["TCP_CONG_BBR"], "y")
        self.assertEqual(mapping["DEFAULT_TCP_CONG"], '"bbr"')
        self.assertEqual(mapping["NTFS3_FS"], "y")
        self.assertEqual(mapping["FOO"], "y")
        self.assertEqual(mapping["BAR"], "n")
        self.assertEqual(mapping["NUM"], "42")
        self.assertEqual(mapping["HEX"], "0x10")
        self.assertEqual(mapping["STR"], '"hello world"')

        args = ek.build_config_args([("FOO", "y"), ("BAR", "n"), ("MOD", "m"), ("NUM", "42"), ("STR", '"bbr"')])
        self.assertEqual(args, ["-e", "FOO", "-d", "BAR", "-m", "MOD", "--set-val", "NUM", "42", "--set-str", "STR", "bbr"])

    def test_rejects_unsafe_or_malformed_tokens(self) -> None:
        for bad in (
            "FOO=y",
            "CONFIG_FOO=yes",
            "CONFIG_FOO=y;rm -rf /",
            'CONFIG_FOO="$(whoami)"',
            'CONFIG_FOO="`id`"',
            'CONFIG_FOO="unterminated',
            "unknown_preset",
        ):
            with self.assertRaises(ek.ExtraKconfigError, msg=f"Should reject {bad!r}"):
                ek.parse_extra_kconfig(bad)

    def test_apply_extra_kconfig_invokes_scripts_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            kdir = tmp / "kernel"
            (kdir / "scripts").mkdir(parents=True)
            recorded = tmp / "recorded.txt"
            stub = kdir / "scripts" / "config"
            stub.write_text(
                f"#!/usr/bin/env python3\nimport sys\nopen({str(recorded)!r}, 'w').write(' '.join(sys.argv[1:]))\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            cfg = tmp / ".config"
            cfg.write_text("# config\n", encoding="utf-8")

            applied = ek.apply_extra_kconfig(kdir, cfg, "lz4, CONFIG_DEBUG_INFO=n")
            self.assertEqual(dict(applied)["ZRAM_DEF_COMP_LZ4"], "y")
            self.assertEqual(dict(applied)["DEBUG_INFO"], "n")
            cmd_line = recorded.read_text(encoding="utf-8")
            self.assertIn(f"--file {cfg}", cmd_line)
            self.assertIn("-e ZRAM_DEF_COMP_LZ4", cmd_line)
            self.assertIn("-d DEBUG_INFO", cmd_line)

    def test_plan_py_validates_and_writes_extra_kconfig(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            out = Path(tmp_str) / "plan.env"
            ok = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "plan.py"),
                    "write-plan",
                    "--device",
                    "marble",
                    "--kernel-source",
                    "aospa-shadedark",
                    "--extra-kconfig",
                    "bbr, CONFIG_NTFS3_FS=y",
                    "--out",
                    str(out),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertIn("EXTRA_KCONFIG='bbr CONFIG_NTFS3_FS=y'", out.read_text(encoding="utf-8"))

            bad = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "plan.py"),
                    "write-plan",
                    "--device",
                    "marble",
                    "--kernel-source",
                    "aospa-shadedark",
                    "--extra-kconfig",
                    "CONFIG_FOO=$(id)",
                    "--out",
                    str(out),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad.returncode, 0)

    def test_all_build_workflows_expose_extra_kconfig(self) -> None:
        for wf_name in ("build-advanced.yml", "build-aospa.yml", "build-custom.yml", "build-pzqqt.yml"):
            text = (ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
            self.assertIn("extra_kconfig:", text, f"{wf_name} missing extra_kconfig input")

    def test_new_presets_expand_expected_symbols(self) -> None:
        parsed = dict(ek.parse_extra_kconfig("wireguard, exfat, erofs, westwood"))
        self.assertEqual(parsed["WIREGUARD"], "y")
        self.assertEqual(parsed["EXFAT_FS"], "y")
        self.assertEqual(parsed["EROFS_FS"], "y")
        self.assertEqual(parsed["EROFS_FS_ZIP"], "y")
        self.assertEqual(parsed["TCP_CONG_WESTWOOD"], "y")
        self.assertEqual(parsed["DEFAULT_TCP_CONG"], '"westwood"')

    def test_verify_extra_kconfig_reports_kept_and_dropped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            cfg = tmp / ".config"
            cfg.write_text(
                "\n".join(
                    [
                        "CONFIG_WIREGUARD=y",
                        "CONFIG_EXFAT_FS=y",
                        "# CONFIG_DEBUG_INFO is not set",
                        "CONFIG_FOO_STUBBORN=y",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            res = ek.verify_extra_kconfig(
                cfg,
                "wireguard, exfat, ntfs3, CONFIG_DEBUG_INFO=n, CONFIG_FOO_STUBBORN=n",
            )
            kept_syms = [s for s, _, _ in res["kept"]]
            dropped_syms = [s for s, _, _ in res["dropped"]]
            self.assertEqual(kept_syms, ["WIREGUARD", "EXFAT_FS", "DEBUG_INFO"])
            self.assertEqual(
                dropped_syms,
                ["NTFS3_FS", "NTFS3_LZX_XPRESS", "NTFS3_FS_POSIX_ACL", "FOO_STUBBORN"],
            )
            status = ek.format_verification_status(res)
            self.assertIn("3/7 kept", status)
            self.assertIn("CONFIG_NTFS3_FS", status)

            rec = tmp / "extra-kconfig-status.txt"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "apply_extra_kconfig.py"),
                    "--verify",
                    "--config-file",
                    str(cfg),
                    "--spec",
                    "wireguard, ntfs3",
                    "--record",
                    str(rec),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("::warning::extra_kconfig override CONFIG_NTFS3_FS=y", proc.stderr)
            self.assertIn("1/4 kept", rec.read_text(encoding="utf-8"))

    def test_config_driven_presets_and_new_curated_presets(self) -> None:
        parsed = dict(ek.parse_extra_kconfig("bpf_jit, f2fs_compress, ttl_hl, zram_writeback, tmpfs_xattr, overlayfs"))
        self.assertEqual(parsed["BPF_JIT_ALWAYS_ON"], "y")
        self.assertEqual(parsed["F2FS_FS_ZSTD"], "y")
        self.assertEqual(parsed["IP_NF_TARGET_TTL"], "y")
        self.assertEqual(parsed["ZRAM_WRITEBACK"], "y")
        self.assertEqual(parsed["TMPFS_XATTR"], "y")
        self.assertEqual(parsed["OVERLAY_FS_REDIRECT_DIR"], "y")

        with tempfile.TemporaryDirectory() as tmp_str:
            custom_presets = Path(tmp_str) / "custom-presets.json"
            custom_presets.write_text(
                '{"my_preset": {"description": "test", "options": {"FOO_BAR": "y"}}}\n',
                encoding="utf-8",
            )
            custom_parsed = dict(ek.parse_extra_kconfig("my_preset", presets_file=custom_presets))
            self.assertEqual(custom_parsed["FOO_BAR"], "y")

            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "apply_extra_kconfig.py"), "--list-presets"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            listed = set(proc.stdout.splitlines())
            self.assertTrue({"bbr", "wireguard", "bpf_jit", "ttl_hl", "f2fs_compress"}.issubset(listed))

    def test_bundles_and_new_presets_expand_and_reject_cycles(self) -> None:
        daily = dict(ek.parse_extra_kconfig("daily"))
        self.assertEqual(daily["TCP_CONG_BBR"], "y")
        self.assertEqual(daily["F2FS_FS_ZSTD"], "y")
        self.assertEqual(daily["ZRAM_DEF_COMP_ZSTD"], "y")
        self.assertEqual(daily["LRU_GEN"], "y")
        self.assertEqual(daily["LRU_GEN_ENABLED"], "y")

        gaming = dict(ek.parse_extra_kconfig("gaming"))
        self.assertEqual(gaming["NTSYNC"], "y")
        self.assertEqual(gaming["JOYSTICK_XPAD"], "y")
        self.assertEqual(gaming["INPUT_UINPUT"], "y")
        self.assertEqual(gaming["UHID"], "y")
        self.assertEqual(gaming["ZRAM_DEF_COMP_LZ4"], "y")

        winlator = dict(ek.parse_extra_kconfig("winlator"))
        self.assertEqual(winlator["NTSYNC"], "y")
        self.assertEqual(winlator["TMPFS_XATTR"], "y")

        container = dict(ek.parse_extra_kconfig("container"))
        self.assertEqual(container["USER_NS"], "y")
        self.assertEqual(container["OVERLAY_FS_REDIRECT_DIR"], "y")
        self.assertEqual(container["BPF_JIT_ALWAYS_ON"], "y")
        self.assertEqual(container["ZRAM_WRITEBACK"], "y")

        otg = dict(ek.parse_extra_kconfig("otg_pro"))
        self.assertEqual(otg["NTFS3_FS"], "y")
        self.assertEqual(otg["USB_NET_CDC_NCM"], "y")
        self.assertEqual(otg["USB_RTL8152"], "y")
        self.assertEqual(otg["USB_CONFIGFS_F_HID"], "y")

        # Explicit directive after a bundle can override a bundled option cleanly
        override = dict(ek.parse_extra_kconfig("daily, CONFIG_LRU_GEN_ENABLED=n"))
        self.assertEqual(override["LRU_GEN_ENABLED"], "n")

        with tempfile.TemporaryDirectory() as tmp_str:
            bad_cycle = Path(tmp_str) / "cycle.json"
            bad_cycle.write_text(
                '{"a": {"description": "a", "includes": ["b"]}, "b": {"description": "b", "includes": ["a"]}}\n',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ek.ExtraKconfigError, "Circular"):
                ek.load_presets(bad_cycle)

            bad_missing = Path(tmp_str) / "missing.json"
            bad_missing.write_text(
                '{"a": {"description": "a", "includes": ["does_not_exist"]}}\n',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ek.ExtraKconfigError, "unknown preset"):
                ek.load_presets(bad_missing)


if __name__ == "__main__":
    unittest.main()
