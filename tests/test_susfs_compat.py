"""Unit tests for scripts/apply_susfs_compat.py."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPAT_SCRIPT = ROOT / "scripts" / "apply_susfs_compat.py"

SAMPLE_PATCH = (
    "diff --git a/fs/namespace.c b/fs/namespace.c\n"
    "--- a/fs/namespace.c\n"
    "+++ b/fs/namespace.c\n"
    "@@ -1,6 +1,11 @@\n"
    " static struct mount *clone_mnt(void) {\n"
    " \tmnt->mnt.mnt_flags = old->mnt.mnt_flags;\n"
    " \tmnt->mnt.mnt_flags &= ~(MNT_WRITE_HOLD|MNT_MARKED|MNT_INTERNAL);\n"
    "+\n"
    "+#ifdef CONFIG_KSU_SUSFS_SUS_MOUNT\n"
    "+\tif (unlikely(is_mnt_ksu_unshared))\n"
    "+\t\tmnt->mnt.mnt_flags |= VFSMOUNT_MNT_FLAGS_KSU_UNSHARED_MNT;\n"
    "+#endif\n"
    " \n"
    " \tatomic_inc(&sb->s_active);\n"
    " }\n"
    "diff --git a/fs/stat.c b/fs/stat.c\n"
    "--- a/fs/stat.c\n"
    "+++ b/fs/stat.c\n"
    "@@ -1,5 +1,14 @@\n"
    " static int vfs_statx(void) {\n"
    " \terror = vfs_getattr(&path, stat, request_mask, flags);\n"
    "+#ifdef CONFIG_KSU_SUSFS_SUS_KSTAT\n"
    "+\tif (stat->result_mask & (STATX_SUS_KSTAT_FUSE | STATX_SUS_KSTAT)) {\n"
    "+\t\tstat->result_mask &= ~(STATX_SUS_KSTAT_FUSE | STATX_SUS_KSTAT);\n"
    "+\t\tgoto bypass_orig_flow;\n"
    "+\t}\n"
    "+#endif\n"
    " \tstat->mnt_id = real_mount(path.mnt)->mnt_id;\n"
    "+#ifdef CONFIG_KSU_SUSFS_SUS_KSTAT\n"
    "+bypass_orig_flow:\n"
    "+#endif\n"
    " \tstat->result_mask |= STATX_MNT_ID;\n"
    " }\n"
    "diff --git a/scripts/kallsyms.c b/scripts/kallsyms.c\n"
    "--- a/scripts/kallsyms.c\n"
    "+++ b/scripts/kallsyms.c\n"
    "@@ -2,11 +2,12 @@\n"
    " static int token_profit[0x10000];\n"
    " static unsigned char best_table[256][2];\n"
    " static unsigned char best_table_len[256];\n"
    " \n"
    "+static int ksu_susfs_symbol_hide;\n"
    " \n"
    " static void usage(void)\n"
    " {\n"
    ' \tfprintf(stderr, "Usage: kallsyms [--all-symbols] "\n'
    '-\t\t\t"[--base-relative] < in.map > out.S\\n");\n'
    '+\t\t\t"[--base-relative] [--ksu-susfs-symbol-hide] < in.map > out.S\\n");\n'
    " \texit(1);\n"
    " }\n"
)


def _write_tree(base: Path, *, umount_flag: bool, stat_err_check: bool, sym_arr: bool) -> None:
    (base / "fs").mkdir(parents=True, exist_ok=True)
    (base / "scripts").mkdir(parents=True, exist_ok=True)

    mask = (
        "MNT_WRITE_HOLD|MNT_MARKED|MNT_INTERNAL|MNT_UMOUNT"
        if umount_flag
        else "MNT_WRITE_HOLD|MNT_MARKED|MNT_INTERNAL"
    )
    (base / "fs" / "namespace.c").write_text(
        "static struct mount *clone_mnt(void) {\n"
        "\tmnt->mnt.mnt_flags = old->mnt.mnt_flags;\n"
        f"\tmnt->mnt.mnt_flags &= ~({mask});\n"
        "\n"
        "\tatomic_inc(&sb->s_active);\n"
        "}\n",
        encoding="utf-8",
    )

    err_lines = "\tif (error)\n\t\tgoto out_path;\n" if stat_err_check else ""
    (base / "fs" / "stat.c").write_text(
        "static int vfs_statx(void) {\n"
        "\terror = vfs_getattr(&path, stat, request_mask, flags);\n"
        f"{err_lines}"
        "\tstat->mnt_id = real_mount(path.mnt)->mnt_id;\n"
        "\tstat->result_mask |= STATX_MNT_ID;\n"
        "}\n",
        encoding="utf-8",
    )

    if sym_arr:
        kallsyms = (
            "/* kallsyms */\n"
            "static void sym_arr_free(struct sym_arr *arr)\n"
            "{\n"
            "\tarr->cnt = 0;\n"
            "\tarr->cap = 0;\n"
            "}\n"
            "\n"
            "static void usage(void)\n"
            "{\n"
            '\tfprintf(stderr, "Usage: kallsyms [--all-symbols] "\n'
            '\t\t\t"[--base-relative] < in.map > out.S\\n");\n'
            "\texit(1);\n"
            "}\n"
        )
    else:
        kallsyms = (
            "/* kallsyms */\n"
            "static int token_profit[0x10000];\n"
            "static unsigned char best_table[256][2];\n"
            "static unsigned char best_table_len[256];\n"
            "\n"
            "\n"
            "static void usage(void)\n"
            "{\n"
            '\tfprintf(stderr, "Usage: kallsyms [--all-symbols] "\n'
            '\t\t\t"[--base-relative] < in.map > out.S\\n");\n'
            "\texit(1);\n"
            "}\n"
        )
    (base / "scripts" / "kallsyms.c").write_text(kallsyms, encoding="utf-8")


class SusfsCompatTests(unittest.TestCase):
    def _run_compat(self, kernel_dir: Path, patch_file: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(COMPAT_SCRIPT), "--kernel-dir", str(kernel_dir), "--patch", str(patch_file)],
            capture_output=True,
            text=True,
        )

    def test_noop_when_patch_already_applies_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = root / "kernel"
            patch_file = root / "50.patch"
            _write_tree(kdir, umount_flag=False, stat_err_check=False, sym_arr=False)
            patch_file.write_text(SAMPLE_PATCH, encoding="utf-8")

            proc = self._run_compat(kdir, patch_file)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("no changes needed", proc.stdout)
            self.assertEqual(patch_file.read_text(encoding="utf-8"), SAMPLE_PATCH)

    def test_adapts_bouquet_backports_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = root / "kernel"
            patch_file = root / "50.patch"
            _write_tree(kdir, umount_flag=True, stat_err_check=True, sym_arr=True)
            patch_file.write_text(SAMPLE_PATCH, encoding="utf-8")

            proc = self._run_compat(kdir, patch_file)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("fs/namespace.c", proc.stdout)
            self.assertIn("fs/stat.c", proc.stdout)
            self.assertIn("scripts/kallsyms.c", proc.stdout)

            applied = subprocess.run(["git", "apply", str(patch_file)], cwd=str(kdir), capture_output=True, text=True)
            self.assertEqual(applied.returncode, 0, applied.stderr)

    def test_adapts_melt_backports_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = root / "kernel"
            patch_file = root / "50.patch"
            _write_tree(kdir, umount_flag=True, stat_err_check=False, sym_arr=True)
            patch_file.write_text(SAMPLE_PATCH, encoding="utf-8")

            proc = self._run_compat(kdir, patch_file)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("fs/namespace.c", proc.stdout)
            self.assertNotIn("fs/stat.c", proc.stdout)
            self.assertIn("scripts/kallsyms.c", proc.stdout)

            applied = subprocess.run(["git", "apply", str(patch_file)], cwd=str(kdir), capture_output=True, text=True)
            self.assertEqual(applied.returncode, 0, applied.stderr)




SAMPLE_KSU_PATCH = (
    "diff --git a/kernel/runtime/ksud_integration.c b/kernel/runtime/ksud_integration.c\n"
    "--- a/kernel/runtime/ksud_integration.c\n"
    "+++ b/kernel/runtime/ksud_integration.c\n"
    "@@ -3,12 +3,15 @@ int ksu_handle_input_handle_event(unsigned int *type, unsigned int *code, int *v\n"
    " {\n"
    "     if (*type == EV_KEY && *code == KEY_VOLUMEDOWN) {\n"
    "         int val = *value;\n"
    "+\n"
    "         if (val) {\n"
    "+\t    // - We cannot call static_branch_disable() here as we are within the\n"
    "+\t    //   spinlock section, which is not sleepable.\n"
    "+            if (is_volumedown_enough(volumedown_pressed_count))\n"
    "+                return 0;\n"
    "             // key pressed, count it\n"
    "             volumedown_pressed_count += 1;\n"
    "-            if (is_volumedown_enough(volumedown_pressed_count)) {\n"
    "-                ksu_stop_input_hook_runtime();\n"
    "-            }\n"
    "         }\n"
    "     }\n"
    " \n"
    "@@ -24,7 +27,3 @@ bool ksu_is_safe_mode()\n"
    "     return false;\n"
    " }\n"
    " \n"
    "-void ksu_stop_input_hook_runtime(void)\n"
    "-{\n"
    "-    return;\n"
    "-}\n"
)


class SusfsKsuCompatTests(unittest.TestCase):
    def _write_ksu_tree(self, ksu_dir: Path, *, with_volup: bool) -> Path:
        f = ksu_dir / "kernel" / "runtime" / "ksud_integration.c"
        f.parent.mkdir(parents=True, exist_ok=True)
        volup = (
            "    if (*type == EV_KEY && *code == KEY_VOLUMEUP) {\n"
            "        int val = *value;\n"
            "        if (val) {\n"
            "            // key pressed, count it\n"
            "            volumeup_pressed_count += 1;\n"
            "            if (is_volumeup_enough(volumeup_pressed_count)) {\n"
            "                ksu_stop_input_hook_runtime();\n"
            "            }\n"
            "        }\n"
            "    }\n\n"
            if with_volup
            else ""
        )
        f.write_text(
            "/* ksud_integration */\n"
            "int ksu_handle_input_handle_event(unsigned int *type, unsigned int *code, int *value)\n"
            "{\n"
            "    if (*type == EV_KEY && *code == KEY_VOLUMEDOWN) {\n"
            "        int val = *value;\n"
            "        if (val) {\n"
            "            // key pressed, count it\n"
            "            volumedown_pressed_count += 1;\n"
            "            if (is_volumedown_enough(volumedown_pressed_count)) {\n"
            "                ksu_stop_input_hook_runtime();\n"
            "            }\n"
            "        }\n"
            "    }\n\n"
            f"{volup}"
            "    return 0;\n"
            "}\n\n"
            "bool ksu_is_safe_mode()\n"
            "{\n"
            "    return false;\n"
            "}\n\n"
            "void ksu_stop_input_hook_runtime(void)\n"
            "{\n"
            "    return;\n"
            "}\n",
            encoding="utf-8",
        )
        return f

    def test_adapts_ksu_patch_for_key_volumeup_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ksu_dir = root / "KernelSU"
            ksud_c = self._write_ksu_tree(ksu_dir, with_volup=True)
            patch_file = root / "10_enable_susfs_for_ksu.patch"
            patch_file.write_text(SAMPLE_KSU_PATCH, encoding="utf-8")

            first = subprocess.run(
                [sys.executable, str(COMPAT_SCRIPT), "--ksu-dir", str(ksu_dir), "--ksu-patch", str(patch_file)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn("ksud_integration.c", first.stdout)

            # Second run must be a clean no-op
            second = subprocess.run(
                [sys.executable, str(COMPAT_SCRIPT), "--ksu-dir", str(ksu_dir), "--ksu-patch", str(patch_file)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn("needs no compatibility changes", second.stdout)

            applied = subprocess.run(["git", "apply", str(patch_file)], cwd=str(ksu_dir), capture_output=True, text=True)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            result = ksud_c.read_text(encoding="utf-8")
            self.assertNotIn("ksu_stop_input_hook_runtime", result)
            self.assertIn("if (is_volumeup_enough(volumeup_pressed_count))\n                return 0;", result)

    def test_noop_when_ksu_tree_has_no_key_volumeup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ksu_dir = root / "KernelSU"
            self._write_ksu_tree(ksu_dir, with_volup=False)
            patch_file = root / "10_enable_susfs_for_ksu.patch"
            patch_file.write_text(SAMPLE_KSU_PATCH, encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, str(COMPAT_SCRIPT), "--ksu-dir", str(ksu_dir), "--ksu-patch", str(patch_file)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("needs no compatibility changes", proc.stdout)
            self.assertEqual(patch_file.read_text(encoding="utf-8"), SAMPLE_KSU_PATCH)


if __name__ == "__main__":
    unittest.main()
