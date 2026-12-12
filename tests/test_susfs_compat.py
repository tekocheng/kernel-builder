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

    def test_build_sh_runs_susfs_compat_before_applying_kernel_patch(self) -> None:
        from tests.helpers import read_build_sources
        build_sh = read_build_sources()
        compat_idx = build_sh.index('python3 "${ROOT}/scripts/apply_susfs_compat.py"')
        apply_idx = build_sh.index('apply_patch "${KERNEL_DIR}" "${kernel_patch}"')
        self.assertLess(compat_idx, apply_idx)

    def test_v2_adapts_pure_insertion_outer_context_drift_and_writes_diff_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = root / "kernel"
            (kdir / "fs" / "proc").mkdir(parents=True)
            # Upstream backport changed outer context lines above/below the intact boundary pair.
            (kdir / "fs" / "proc" / "base.c").write_text(
                "static int proc_pid_readlink(struct dentry *dentry)\n"
                "{\n"
                "\tint backported_prep = 1;\n"
                "\terror = proc_exe_link(dentry, &path);\n"
                "\tif (error)\n"
                "\t\treturn error;\n"
                "\tbackported_cleanup();\n"
                "}\n",
                encoding="utf-8",
            )
            patch_file = root / "50.patch"
            patch_file.write_text(
                "diff --git a/fs/proc/base.c b/fs/proc/base.c\n"
                "--- a/fs/proc/base.c\n"
                "+++ b/fs/proc/base.c\n"
                "@@ -1,7 +1,11 @@\n"
                " static int proc_pid_readlink(struct dentry *dentry)\n"
                " {\n"
                " \tint old_prep = 0;\n"
                " \terror = proc_exe_link(dentry, &path);\n"
                "+#ifdef CONFIG_KSU_SUSFS_SUS_PATH\n"
                "+\tif (susfs_is_inode_sus_path(d_inode(dentry)))\n"
                "+\t\treturn -ENOENT;\n"
                "+#endif\n"
                " \tif (error)\n"
                " \t\treturn error;\n"
                " \told_cleanup();\n"
                " }\n",
                encoding="utf-8",
            )
            diff_out = root / "susfs-autofix.diff"
            report_out = root / "autofix-report.txt"

            proc = subprocess.run(
                [
                    sys.executable,
                    str(COMPAT_SCRIPT),
                    "--target-dir",
                    str(kdir),
                    "--patch",
                    str(patch_file),
                    "--diff-out",
                    str(diff_out),
                    "--report-out",
                    str(report_out),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("fs/proc/base.c", proc.stdout)
            self.assertTrue(diff_out.is_file())
            self.assertIn("backported_prep", diff_out.read_text(encoding="utf-8"))
            self.assertIn("fs/proc/base.c", report_out.read_text(encoding="utf-8"))

            applied = subprocess.run(["git", "apply", str(patch_file)], cwd=str(kdir), capture_output=True, text=True)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            final_src = (kdir / "fs" / "proc" / "base.c").read_text(encoding="utf-8")
            self.assertIn("CONFIG_KSU_SUSFS_SUS_PATH", final_src)
            self.assertIn("backported_prep", final_src)

    def test_v2_adapts_top_of_file_include_drift(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = root / "kernel"
            (kdir / "fs").mkdir(parents=True)
            (kdir / "fs" / "readdir.c").write_text(
                "#include <linux/stddef.h>\n"
                "#include <linux/kernel.h>\n"
                "#include <linux/fs.h>\n"
                "#include <linux/new_backport_header.h>\n"
                "\n"
                "int iterate_dir(void) { return 0; }\n",
                encoding="utf-8",
            )
            patch_file = root / "50.patch"
            patch_file.write_text(
                "diff --git a/fs/readdir.c b/fs/readdir.c\n"
                "--- a/fs/readdir.c\n"
                "+++ b/fs/readdir.c\n"
                "@@ -1,5 +1,8 @@\n"
                " #include <linux/stddef.h>\n"
                " #include <linux/kernel.h>\n"
                " #include <linux/fs.h>\n"
                "+#ifdef CONFIG_KSU_SUSFS\n"
                "+#include <linux/susfs_def.h>\n"
                "+#endif\n"
                " #include <linux/removed_old_header.h>\n"
                " \n",
                encoding="utf-8",
            )
            proc = self._run_compat(kdir, patch_file)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            applied = subprocess.run(["git", "apply", str(patch_file)], cwd=str(kdir), capture_output=True, text=True)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertIn("#include <linux/susfs_def.h>", (kdir / "fs" / "readdir.c").read_text(encoding="utf-8"))

    def test_v2_adapts_official_ksu_hook_with_deletion_outer_context_drift(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ksu_dir = root / "KernelSU"
            (ksu_dir / "kernel").mkdir(parents=True)
            (ksu_dir / "kernel" / "sucompat.c").write_text(
                "int ksu_handle_faccessat(int *dfd)\n"
                "{\n"
                "\tint updated_upstream_helper = 1;\n"
                "\tif (!ksu_sucompat_non_root)\n"
                "\t\treturn 0;\n"
                "\treturn ksu_check_path(dfd);\n"
                "}\n",
                encoding="utf-8",
            )
            hook_patch = root / "10_enable_susfs_for_ksu.patch"
            hook_patch.write_text(
                "diff --git a/kernel/sucompat.c b/kernel/sucompat.c\n"
                "--- a/kernel/sucompat.c\n"
                "+++ b/kernel/sucompat.c\n"
                "@@ -1,7 +1,7 @@\n"
                " int ksu_handle_faccessat(int *dfd)\n"
                " {\n"
                " \tint old_upstream_helper = 0;\n"
                "-\tif (!ksu_sucompat_non_root)\n"
                "+\tif (!ksu_sucompat_non_root || susfs_is_current_proc_umounted())\n"
                " \t\treturn 0;\n"
                " \treturn ksu_check_path(dfd);\n"
                " }\n",
                encoding="utf-8",
            )
            proc = self._run_compat(ksu_dir, hook_patch)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("kernel/sucompat.c", proc.stdout)
            applied = subprocess.run(["git", "apply", str(hook_patch)], cwd=str(ksu_dir), capture_output=True, text=True)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertIn("susfs_is_current_proc_umounted()", (ksu_dir / "kernel" / "sucompat.c").read_text(encoding="utf-8"))

    def test_v2_refuses_ambiguous_anchor_and_preserves_original_patch_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kdir = root / "kernel"
            (kdir / "fs").mkdir(parents=True)
            # Identical boundary pair appears TWICE -> ambiguous -> MUST refuse.
            (kdir / "fs" / "namei.c").write_text(
                "void fn1(void) {\n"
                "\tprep_a();\n"
                "\terror = lookup_fast(nd);\n"
                "\tif (error)\n"
                "\t\treturn;\n"
                "}\n"
                "void fn2(void) {\n"
                "\tprep_b();\n"
                "\terror = lookup_fast(nd);\n"
                "\tif (error)\n"
                "\t\treturn;\n"
                "}\n",
                encoding="utf-8",
            )
            orig_patch = (
                "diff --git a/fs/namei.c b/fs/namei.c\n"
                "--- a/fs/namei.c\n"
                "+++ b/fs/namei.c\n"
                "@@ -1,6 +1,9 @@\n"
                " void fn1(void) {\n"
                " \told_prep();\n"
                " \terror = lookup_fast(nd);\n"
                "+#ifdef CONFIG_KSU_SUSFS\n"
                "+\tsusfs_hook();\n"
                "+#endif\n"
                " \tif (error)\n"
                " \t\treturn;\n"
                " }\n"
            )
            patch_file = root / "50.patch"
            patch_file.write_text(orig_patch, encoding="utf-8")

            proc = self._run_compat(kdir, patch_file)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(patch_file.read_text(encoding="utf-8"), orig_patch)

    def test_v2_refuses_when_deleted_line_changed_upstream(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ksu_dir = root / "KernelSU"
            (ksu_dir / "kernel").mkdir(parents=True)
            (ksu_dir / "kernel" / "sucompat.c").write_text(
                "int ksu_handle_faccessat(void)\n"
                "{\n"
                "\tif (!ksu_totally_rewritten_flag)\n"
                "\t\treturn 0;\n"
                "}\n",
                encoding="utf-8",
            )
            orig_patch = (
                "diff --git a/kernel/sucompat.c b/kernel/sucompat.c\n"
                "--- a/kernel/sucompat.c\n"
                "+++ b/kernel/sucompat.c\n"
                "@@ -1,5 +1,5 @@\n"
                " int ksu_handle_faccessat(void)\n"
                " {\n"
                "-\tif (!ksu_sucompat_non_root)\n"
                "+\tif (!ksu_sucompat_non_root || susfs_is_current_proc_umounted())\n"
                " \t\treturn 0;\n"
                " }\n"
            )
            patch_file = root / "10.patch"
            patch_file.write_text(orig_patch, encoding="utf-8")

            proc = self._run_compat(ksu_dir, patch_file)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(patch_file.read_text(encoding="utf-8"), orig_patch)


if __name__ == "__main__":
    unittest.main()
