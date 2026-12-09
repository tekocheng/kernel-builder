"""Unit tests for Droidspaces GKI kABI patching, config flags, and workflow wiring."""

from __future__ import annotations

import importlib.util
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
DS_SCRIPT = ROOT / "scripts" / "apply_droidspaces.py"

SPEC_DS = importlib.util.spec_from_file_location("apply_droidspaces_mod", DS_SCRIPT)
assert SPEC_DS and SPEC_DS.loader
ds = importlib.util.module_from_spec(SPEC_DS)
SPEC_DS.loader.exec_module(ds)

SPEC_PLAN = importlib.util.spec_from_file_location("plan_for_ds", ROOT / "scripts" / "plan.py")
assert SPEC_PLAN and SPEC_PLAN.loader
plan = importlib.util.module_from_spec(SPEC_PLAN)
SPEC_PLAN.loader.exec_module(plan)

SCHED_510 = """struct task_struct {
	struct nameidata		*nameidata;

#ifdef CONFIG_SYSVIPC
	struct sysv_sem			sysvsem;
	struct sysv_shm			sysvshm;
#endif
#ifdef CONFIG_DETECT_HUNG_TASK
	unsigned long			last_switch_count;
#endif
	ANDROID_KABI_USE(1, void *pf_io_worker);
	ANDROID_KABI_RESERVE(3);
	ANDROID_KABI_RESERVE(4);
	ANDROID_KABI_RESERVE(5);
	ANDROID_KABI_RESERVE(6);
	ANDROID_KABI_RESERVE(7);
	ANDROID_KABI_RESERVE(8);

	/*
	 * New fields for task_struct should be added above here
	 */
};
"""

SCHED_66_RV = """struct task_struct {
	struct nameidata		*nameidata;

#ifdef CONFIG_SYSVIPC
	struct sysv_sem			sysvsem;
	struct sysv_shm			sysvshm;
#endif
	ANDROID_KABI_RESERVE(3);
	ANDROID_KABI_RESERVE(4);
	ANDROID_KABI_RESERVE(5);
	ANDROID_KABI_RESERVE(6);
	ANDROID_KABI_RESERVE(7);
	ANDROID_KABI_RESERVE(8);

#ifdef CONFIG_RV
	union rv_task_monitor		rv[RV_PER_TASK_MONITORS];
#endif
};
"""

SCHED_612 = """struct task_struct {
	int				normal_prio;
	unsigned int			rt_priority;
	struct sched_entity		se;

#ifdef CONFIG_SYSVIPC
	struct sysv_sem			sysvsem;
	struct sysv_shm			sysvshm;
#endif
};
"""

USER_510 = """struct user_struct {
#ifdef CONFIG_POSIX_MQUEUE
	/* protected by mq_lock */
	unsigned long mq_bytes;
#endif
	ANDROID_KABI_RESERVE(1);
	ANDROID_KABI_RESERVE(2);
	ANDROID_OEM_DATA_ARRAY(1, 2);
};
"""

USER_66 = """struct user_struct {
	unsigned long locked_shm;
	ANDROID_KABI_RESERVE(1);
	ANDROID_KABI_RESERVE(2);
	ANDROID_OEM_DATA_ARRAY(1, 2);
};
"""


class DroidspacesKabiTests(unittest.TestCase):
    def _make_tree(self, tmp: Path, ver: int, patch: int, sched: str, user: str) -> Path:
        (tmp / "Makefile").write_text(f"VERSION = {ver}\nPATCHLEVEL = {patch}\nSUBLEVEL = 0\n", encoding="utf-8")
        (tmp / "include" / "linux" / "sched").mkdir(parents=True)
        (tmp / "include" / "linux" / "sched.h").write_text(sched, encoding="utf-8")
        (tmp / "include" / "linux" / "sched" / "user.h").write_text(user, encoding="utf-8")
        return tmp

    def test_patches_gki_510_sysvipc_and_posix_mqueue_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tree = self._make_tree(Path(td), 5, 10, SCHED_510, USER_510)
            tag = ds.apply_kabi_patches(tree)
            self.assertEqual(tag, "kabi-6_7_8+mq-1")
            sched_out = (tree / "include/linux/sched.h").read_text(encoding="utf-8")
            user_out = (tree / "include/linux/sched/user.h").read_text(encoding="utf-8")
            self.assertIn("// struct sysv_sem", sched_out)
            self.assertIn("ANDROID_KABI_USE(6, struct sysv_sem sysvsem);", sched_out)
            self.assertIn("ANDROID_KABI_RESERVE(7); ANDROID_KABI_RESERVE(8), struct sysv_shm sysvshm", sched_out)
            self.assertIn("//unsigned long mq_bytes;", user_out)
            self.assertIn("ANDROID_KABI_USE(1, unsigned long mq_bytes);", user_out)

            # Second run must be a clean no-op
            self.assertEqual(ds.apply_kabi_patches(tree), "kabi-existing+mq-existing")

    def test_patches_gki_66_with_config_rv_and_skips_mqueue(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tree = self._make_tree(Path(td), 6, 6, SCHED_66_RV, USER_66)
            tag = ds.apply_kabi_patches(tree)
            self.assertEqual(tag, "kabi-6_7_8")
            sched_out = (tree / "include/linux/sched.h").read_text(encoding="utf-8")
            self.assertIn("ANDROID_KABI_USE(6, struct sysv_sem sysvsem);", sched_out)
            self.assertIn("#ifdef CONFIG_RV", sched_out)
            self.assertEqual((tree / "include/linux/sched/user.h").read_text(encoding="utf-8"), USER_66)

    def test_falls_back_to_slots_3_4_5_when_6_7_8_are_taken(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            busy = SCHED_510.replace("ANDROID_KABI_RESERVE(6);", "ANDROID_KABI_USE(6, void *other);")
            tree = self._make_tree(Path(td), 5, 10, busy, USER_510)
            tag = ds.apply_kabi_patches(tree)
            self.assertEqual(tag, "kabi-3_4_5+mq-1")
            sched_out = (tree / "include/linux/sched.h").read_text(encoding="utf-8")
            self.assertIn("ANDROID_KABI_USE(3, struct sysv_sem sysvsem);", sched_out)

    def test_patches_gki_612_plus_with_packed_unions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tree = self._make_tree(Path(td), 6, 12, SCHED_612, USER_66)
            tag = ds.apply_kabi_patches(tree)
            self.assertEqual(tag, "kabi-6.12+")
            sched_out = (tree / "include/linux/sched.h").read_text(encoding="utf-8")
            self.assertIn("__kabi_ignored_0", sched_out)
            self.assertIn("// struct sysv_sem", sched_out)
            self.assertEqual(ds.apply_kabi_patches(tree), "kabi-6.12-existing")

    def test_config_mode_enables_abi_safe_options_and_never_touches_kabi_breaking_limits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tree = Path(td)
            (tree / "scripts").mkdir()
            log_file = tree / "args.txt"
            fake_cfg = tree / "scripts" / "config"
            fake_cfg.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > \"{log_file}\"\n", encoding="utf-8")
            fake_cfg.chmod(fake_cfg.stat().st_mode | stat.S_IXUSR)
            cfg_file = tree / ".config"
            cfg_file.write_text("", encoding="utf-8")
            ds.apply_kconfig(tree, cfg_file)
            recorded = log_file.read_text(encoding="utf-8").splitlines()
            for opt in ("SYSVIPC", "POSIX_MQUEUE", "IPC_NS", "PID_NS", "DEVTMPFS", "USER_NS", "MACVLAN"):
                self.assertIn(opt, recorded)
            self.assertNotIn("CFS_BANDWIDTH", recorded)
            self.assertNotIn("CGROUP_PIDS", recorded)


class DroidspacesIntegrationTests(unittest.TestCase):
    def test_plan_writes_enable_droidspaces_flag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "plan.env"
            args = SimpleNamespace(
                device="marble",
                kernel_name="",
                kernel_source="lineage",
                source_ref="",
                custom_type="manifest",
                custom_source="",
                custom_path="",
                manager="kernelsu",
                manager_ref="",
                susfs="none",
                nomount="none",
                droidspaces="true",
                toolchain="auto",
                lto="thin",
                build_scope="image-only",
                ccache="true",
                uname_hash="true",
                uname_run_id="auto",
                out=str(out),
            )
            plan.write_plan(args)
            text = out.read_text(encoding="utf-8")
            self.assertIn("ENABLE_DROIDSPACES=true", text)

    def test_workflows_and_build_script_wire_droidspaces(self) -> None:
        for name in ("build-aospa.yml", "build-advanced.yml", "build-custom.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertIn("droidspaces:", text, name)
        adv = (ROOT / ".github" / "workflows" / "build-advanced.yml").read_text(encoding="utf-8")
        self.assertIn("ENABLE_DROIDSPACES: ${{ inputs.droidspaces }}", adv)
        self.assertIn("./.github/actions/build-single-kernel", adv)
        self.assertIn("./.github/actions/build-menu-kernel", adv)
        for act in ("build-single-kernel", "build-menu-kernel"):
            act_text = (ROOT / ".github" / "actions" / act / "action.yml").read_text(encoding="utf-8")
            self.assertIn("BUILD_STAGE: patch-droidspaces", act_text, act)
        from tests.helpers import BUILD_MODULES, read_build_sources
        build_sh = read_build_sources()
        self.assertIn("apply_droidspaces()", build_sh)
        self.assertIn("scripts/apply_droidspaces.py", build_sh)
        for mod in BUILD_MODULES:
            proc = subprocess.run(["bash", "-n", str(mod)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"{mod}: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
