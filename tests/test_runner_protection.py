"""Unit tests for runner OOM/heartbeat starvation protections."""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class RunnerProtectionTests(unittest.TestCase):
    def test_runner_json_uses_safe_swappiness_and_no_lto_swap(self) -> None:
        cfg = json.loads((ROOT / "config" / "runner.json").read_text(encoding="utf-8"))
        swap = cfg["swap"]
        self.assertLessEqual(swap["swappiness"], 20, "High swappiness thrashes disk on thin/no-LTO builds")
        self.assertGreaterEqual(swap["swappiness_full_lto"], 40, "Full LTO needs balanced swappiness so runner binaries are not evicted")
        self.assertLessEqual(swap["swappiness_full_lto"], 100)
        self.assertGreaterEqual(swap["size_gb"], 16)
        self.assertGreaterEqual(swap["size_gb_full_lto"], 24)
        self.assertGreaterEqual(swap["size_gb_no_lto"], 4)

    def test_runner_setup_protects_agent_and_enables_safety_swap(self) -> None:
        action = (ROOT / ".github" / "actions" / "runner-setup" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("effective_swap_gb", action)
        self.assertIn("effective_swappiness", action)
        self.assertIn("swapon -p 100 /dev/zram0", action)
        self.assertIn("swapon -p 10 /swapfile", action)
        self.assertIn("Runner.Listener", action)
        self.assertIn("Runner.Worker", action)
        self.assertIn("oom_score_adj", action)
        self.assertIn("-1000", action)
        self.assertIn("renice -n -5", action)
        self.assertIn("ionice -c 1 -n 4", action)
        self.assertIn("vm.vfs_cache_pressure=50", action)

    def test_aosp_workflow_respects_toolchain_max_jobs(self) -> None:
        aosp = (ROOT / ".github" / "workflows" / "build-aosp.yml").read_text(encoding="utf-8")
        self.assertNotIn("JOBS_FORCE", aosp)
        aospa = (ROOT / ".github" / "workflows" / "build-aospa.yml").read_text(encoding="utf-8")
        self.assertNotIn("JOBS_FORCE", aospa)

    def test_build_script_caps_thinlto_jobs_and_deprioritizes_make(self) -> None:
        from tests.helpers import BUILD_MODULES, read_build_sources
        build_sh = read_build_sources()
        self.assertIn("mem_gib <= 18", build_sh)
        self.assertIn("default_lto_jobs=2", build_sh)
        self.assertIn('common+=(LD="${wrapper}")', build_sh)
        self.assertIn('common+=(LD="${full_wrapper}")', build_sh)
        self.assertNotIn("HOSTLD=", build_sh)
        self.assertEqual(build_sh.count(r'"\$arg" == "--version" || "\$arg" == "-v" || "\$arg" == "-V"'), 2)
        self.assertIn("ld-fulllto-wrapper", build_sh)
        self.assertIn("--threads=${lld_threads}", build_sh)
        self.assertIn("ionice -c 2 -n 7", build_sh)
        self.assertIn("nice -n 5", build_sh)
        self.assertIn("/proc/self/oom_score_adj", build_sh)
        self.assertIn("unset LOCALVERSION LD", build_sh)
        self.assertIn('"--thinlto-cache-dir=${cache}"', build_sh)
        self.assertIn("all|build-kernel|menu-stock|menu-manager|menu-package)", build_sh)
        for mod in BUILD_MODULES:
            proc = subprocess.run(["bash", "-n", str(mod)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"{mod}: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
