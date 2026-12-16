import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from scripts import lkm_release, lkm_repack_nomount

ROOT = Path(__file__).resolve().parents[1]
AOSPA_LKM_SH = ROOT / "scripts" / "aospa_lkm.sh"
NOTIFY_LKM_SH = ROOT / "scripts" / "notify_lkm_telegram.sh"
CONFIG_FILE = ROOT / "config" / "aospa-lkm.json"
MANIFEST_XML = ROOT / "lkm" / "manifest.xml"


class AospaLkmTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def _run_lkm(self, stage: str, env_extra: dict[str, str]) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["ROOT"] = str(ROOT)
        env["CONFIG_FILE"] = str(CONFIG_FILE)
        env.update(env_extra)
        return subprocess.run(
            ["bash", str(AOSPA_LKM_SH), stage],
            capture_output=True,
            text=True,
            env=env,
        )

    def test_prepare_matrix_and_resolve_variant(self) -> None:
        gh_out = self.dir / "gh_out.txt"
        res = self._run_lkm(
            "prepare-matrix",
            {"KSU_VARIANT": "KernelSU-Next", "INCLUDE_NOMOUNT": "true", "GITHUB_OUTPUT": str(gh_out)},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn('variants=["KernelSU-Next"]', gh_out.read_text(encoding="utf-8"))

        gh_out.write_text("", encoding="utf-8")
        res_all = self._run_lkm(
            "prepare-matrix",
            {"KSU_VARIANT": "All", "INCLUDE_NOMOUNT": "true", "GITHUB_OUTPUT": str(gh_out)},
        )
        self.assertEqual(res_all.returncode, 0, res_all.stderr)
        cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        self.assertIn(f'variants={json.dumps(list(cfg["variants"].keys()), separators=(",", ":"))}', gh_out.read_text(encoding="utf-8"))

        # NoMount-only without include_nomount must fail
        bad_nm = self._run_lkm(
            "prepare-matrix",
            {"KSU_VARIANT": "NoMount-only", "INCLUDE_NOMOUNT": "false"},
        )
        self.assertNotEqual(bad_nm.returncode, 0)

        # All with ksu_ref must fail
        bad_all = self._run_lkm(
            "prepare-matrix",
            {"KSU_VARIANT": "All", "KSU_REF": "v1.0.0"},
        )
        self.assertNotEqual(bad_all.returncode, 0)

        # resolve-variant for NoMount-only and SukiSU-Nova
        gh_out.write_text("", encoding="utf-8")
        res_v = self._run_lkm("resolve-variant", {"KSU_VARIANT": "NoMount-only", "GITHUB_OUTPUT": str(gh_out)})
        self.assertEqual(res_v.returncode, 0, res_v.stderr)
        txt = gh_out.read_text(encoding="utf-8")
        self.assertIn("include_ksu=false", txt)
        self.assertIn("artifact_name=lkm-nomount-only", txt)

        gh_out.write_text("", encoding="utf-8")
        res_v2 = self._run_lkm("resolve-variant", {"KSU_VARIANT": "SukiSU-Nova", "GITHUB_OUTPUT": str(gh_out)})
        self.assertEqual(res_v2.returncode, 0, res_v2.stderr)
        txt2 = gh_out.read_text(encoding="utf-8")
        self.assertIn("include_ksu=true", txt2)
        self.assertIn("repo=SukiSU-Nova/SukiSU-Nova", txt2)

    def test_prepare_manifest_rewrites_branch_and_rejects_unknown(self) -> None:
        out_xml = self.dir / "manifest-beryl.xml"
        res = self._run_lkm(
            "prepare-manifest",
            {"SOURCE_BRANCH": "beryl", "IN_MANIFEST": str(MANIFEST_XML), "OUT_MANIFEST": str(out_xml)},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        root = ET.parse(out_xml).getroot()
        revs = [p.attrib.get("revision") for p in root.findall("project")]
        self.assertEqual(revs.count("beryl"), 4)
        self.assertNotIn("calcite", revs)

        bad = self._run_lkm(
            "prepare-manifest",
            {"SOURCE_BRANCH": "nonexistent", "IN_MANIFEST": str(MANIFEST_XML), "OUT_MANIFEST": str(out_xml)},
        )
        self.assertNotEqual(bad.returncode, 0)

    def test_checkout_kernel_ref_parses_aospa_triple(self) -> None:
        def make_repo(name: str) -> tuple[Path, str, str]:
            rdir = self.dir / name
            rdir.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=rdir, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.test"], cwd=rdir, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=rdir, check=True)
            (rdir / "a.txt").write_text("v1\n", encoding="utf-8")
            subprocess.run(["git", "add", "a.txt"], cwd=rdir, check=True)
            subprocess.run(["git", "commit", "-qm", "c1"], cwd=rdir, check=True)
            sha1 = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=rdir, text=True).strip()
            (rdir / "a.txt").write_text("v2\n", encoding="utf-8")
            subprocess.run(["git", "commit", "-qam", "c2"], cwd=rdir, check=True)
            sha2 = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=rdir, text=True).strip()
            return rdir, sha1, sha2

        kdir, k1, _ = make_repo("sm8450")
        mdir, m1, _ = make_repo("sm8450-modules")
        ddir, d1, _ = make_repo("sm8450-devicetrees")

        triple = f"5.10.272-calcite-{k1[:10]}-m{m1[:8]}-d{d1[:8]}"
        res = self._run_lkm(
            "checkout-kernel-ref",
            {
                "KERNEL_REF": triple,
                "KERNEL_TREE": str(kdir),
                "MODULES_TREE": str(mdir),
                "DT_TREE": str(ddir),
                "GH_API_RESOLVE": "false",
            },
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=kdir, text=True).strip(), k1)
        self.assertEqual(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=mdir, text=True).strip(), m1)
        self.assertEqual(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ddir, text=True).strip(), d1)

    def test_repack_nomount_verifies_abi_elf_and_strips_generic_lkms(self) -> None:
        upstream = self.dir / "upstream-nomount.zip"
        with zipfile.ZipFile(upstream, "w") as zf:
            zf.writestr("module.prop", "id=nomount\nversion=v2.0\nupdateJson=https://example.test/update.json\n")
            zf.writestr("customize.sh", "#!/system/bin/sh\nNM_REQUIRED_VER=3\n")
            zf.writestr("lkm/nomount-android12-5.10.ko", b"\x7fELFgeneric1")
            zf.writestr("lkm/nomount-android14-6.1.ko", b"\x7fELFgeneric2")

        ko = self.dir / "nomount.ko"
        ko.write_bytes(b"\x7fELFmarble-nomount-binary")

        nm_src = self.dir / "nm_src"
        nm_src.mkdir()
        (nm_src / "nomount.h").write_text('#define NOMOUNT_BASE_VERSION 3\n', encoding="utf-8")

        out_zip = self.dir / "NoMount-marble-calcite-v2.0.zip"
        meta = lkm_repack_nomount.repack_nomount(
            nomount_ko=ko,
            out_zip=out_zip,
            source_branch="calcite",
            vermagic="5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3 SMP preempt mod_unload modversions aarch64",
            upstream_zip=upstream,
            nomount_tag="v2.0",
            nomount_src_dir=nm_src,
            config_file=CONFIG_FILE,
        )
        self.assertEqual(meta["NOMOUNT_KO_PATH"], "lkm/nomount-android12-5.10.ko")
        self.assertEqual(meta["NOMOUNT_ABI_VERSION"], "3")
        with zipfile.ZipFile(out_zip, "r") as zf:
            self.assertIsNone(zf.testzip())
            names = set(zf.namelist())
            self.assertIn("lkm/nomount-android12-5.10.ko", names)
            self.assertNotIn("lkm/nomount-android14-6.1.ko", names)
            self.assertEqual(zf.read("lkm/nomount-android12-5.10.ko"), b"\x7fELFmarble-nomount-binary")
            prop = zf.read("module.prop").decode("utf-8")
            self.assertNotIn("updateJson=", prop)
            self.assertIn("version=v2.0 [marble-calcite]", prop)

        # Older driver ABI must hard-fail
        (nm_src / "nomount.h").write_text('#define NOMOUNT_BASE_VERSION 2\n', encoding="utf-8")
        with self.assertRaises(SystemExit) as ctx:
            lkm_repack_nomount.repack_nomount(
                nomount_ko=ko,
                out_zip=self.dir / "fail.zip",
                source_branch="calcite",
                upstream_zip=upstream,
                nomount_src_dir=nm_src,
                config_file=CONFIG_FILE,
            )
        self.assertIn("older than module NM_REQUIRED_VER", str(ctx.exception))

    def test_lkm_release_deduplicates_nomount_and_writes_checksums(self) -> None:
        art = self.dir / "artifacts"
        for var, ver in (("KernelSU-Official", "32400"), ("KernelSU-Next", "33100")):
            d = art / f"lkm-{var}"
            d.mkdir(parents=True)
            (d / "kernelsu.ko").write_bytes(b"\x7fELF" + var.encode())
            (d / "nomount.ko").write_bytes(b"\x7fELFnm")
            (d / "NoMount-marble-calcite-v2.0.zip").write_bytes(b"PK\x03\x04nmzip")
            (d / "build-info.txt").write_text(
                f"KernelSU variant: {var}\n"
                f"KernelSU version: {ver}\n"
                f"Vermagic: 5.10.272-calcite-abc1234567 SMP\n"
                f"Kernel: abcdef1234567890\n"
                f"NoMount tag: v2.0\n"
                f"Module LKM: lkm/nomount-android12-5.10.ko\n",
                encoding="utf-8",
            )

        rel_dir = self.dir / "release-assets"
        notes = self.dir / "release-notes.md"
        assets = lkm_release.prepare_lkm_release(
            artifacts_dir=art,
            release_dir=rel_dir,
            notes_file=notes,
            source_branch="calcite",
            run_number="42",
        )
        self.assertIn("NoMount-marble-calcite-v2.0.zip", assets)
        self.assertIn("kernelsu-lkm-KernelSU-Official-calcite.zip", assets)
        self.assertIn("kernelsu-lkm-KernelSU-Next-calcite.zip", assets)
        self.assertTrue((rel_dir / "SHA256SUMS.txt").is_file())
        notes_txt = notes.read_text(encoding="utf-8")
        self.assertIn("## AOSPA Marble LKM (calcite)", notes_txt)
        self.assertNotIn("| r42)", notes_txt)
        self.assertIn("<!-- release-audit:{", notes_txt)
        self.assertIn('"source":"aospa-lkm"', notes_txt)
        self.assertIn("`32400`", notes_txt)
        self.assertIn("`33100`", notes_txt)

    def test_notify_lkm_telegram_is_zero_emoji_and_keeps_github_links_out_of_public_channel(self) -> None:
        # Static zero-emoji guard on notify_lkm_telegram.sh
        script_txt = NOTIFY_LKM_SH.read_text(encoding="utf-8")
        emoji_re = re.compile(r"[\U0001F000-\U0001FAFF\u2139\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")
        self.assertIsNone(emoji_re.search(script_txt), "notify_lkm_telegram.sh must contain zero emojis")

        stub_bin = self.dir / "bin"
        stub_bin.mkdir()
        curl_log = self.dir / "curl.log"
        curl_stub = stub_bin / "curl"
        curl_stub.write_text(
            f'#!/bin/sh\nprintf "%s\\n---\\n" "$*" >> "{curl_log}"\necho "{{\\"ok\\":true}}"\n',
            encoding="utf-8",
        )
        curl_stub.chmod(0o755)

        ksu_zip = self.dir / "kernelsu-lkm-KernelSU-Official-calcite.zip"
        nm_zip = self.dir / "NoMount-marble-calcite-v2.0.zip"
        ksu_zip.write_bytes(b"zip1")
        nm_zip.write_bytes(b"zip2")

        env = dict(os.environ)
        env.update(
            {
                "PATH": f"{stub_bin}:{env.get('PATH', '')}",
                "TELEGRAM_BOT_TOKEN": "123:TOK",
                "TELEGRAM_CHAT_ID": "-100999",
                "TELEGRAM_ADMIN_CHAT_ID": "777",
                "JOB_STATUS": "success",
                "SOURCE_BRANCH": "calcite",
                "KSU_VARIANT": "KernelSU-Official",
                "INCLUDE_KSU": "true",
                "INCLUDE_NOMOUNT": "true",
                "KSU_VERSION": "32400",
                "LKM_VERMAGIC": "5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3 SMP",
                "NOMOUNT_TAG": "v2.0",
                "NOMOUNT_KO_PATH": "lkm/nomount-android12-5.10.ko",
                "KSU_BUNDLE_ZIP": str(ksu_zip),
                "NOMOUNT_ZIP_PATH": str(nm_zip),
                "RUN_NUMBER": "7",
                "RUN_URL": "https://github.com/tekocheng/kernel-builder/actions/runs/999",
            }
        )
        res = subprocess.run(["bash", str(NOTIFY_LKM_SH)], capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = [c for c in curl_log.read_text(encoding="utf-8").split("---\n") if c.strip()]
        pub_calls = [c for c in calls if "chat_id=-100999" in c]
        adm_calls = [c for c in calls if "chat_id=777" in c]
        self.assertEqual(len(pub_calls), 2)
        self.assertEqual(len(adm_calls), 1)
        for pc in pub_calls:
            self.assertNotIn("actions/runs/", pc, "Public channel caption must not include Run Logs URLs")
            self.assertIsNone(emoji_re.search(pc))
        self.assertIn("32400", pub_calls[0])
        self.assertIn("Manager APK: https://t.me/KernelSU_group/3234", pub_calls[0])
        self.assertIn("github.com/tekocheng/kernel-builder/actions/runs/999", adm_calls[0])

        # Public LKM channel attaches [Releases, Hub] buttons on final item when REPO_URL/KERNEL_HUB_URL set
        curl_log.write_text("", encoding="utf-8")
        btn_env = dict(env)
        btn_env["RELEASE_TAG"] = "lkm-calcite-r7"
        btn_env["REPO_URL"] = "https://github.com/tekocheng/kernel-builder"
        btn_env["KERNEL_HUB_URL"] = "https://tekocheng.github.io/kernel-builder/"
        res_btn = subprocess.run(["bash", str(NOTIFY_LKM_SH)], capture_output=True, text=True, env=btn_env)
        self.assertEqual(res_btn.returncode, 0, res_btn.stderr)
        btn_pub = [c for c in curl_log.read_text(encoding="utf-8").split("---\n") if "chat_id=-100999" in c]
        self.assertEqual(len(btn_pub), 2)
        self.assertNotIn("reply_markup=", btn_pub[0])
        self.assertIn("reply_markup=", btn_pub[1])
        self.assertIn("https://github.com/tekocheng/kernel-builder/releases/tag/lkm-calcite-r7", btn_pub[1])
        self.assertIn("https://tekocheng.github.io/kernel-builder/", btn_pub[1])
        self.assertNotIn("Run Logs", btn_pub[1])

        curl_log.write_text("", encoding="utf-8")
        btn_env["TELEGRAM_INLINE_BUTTONS"] = "false"
        res_nobtn = subprocess.run(["bash", str(NOTIFY_LKM_SH)], capture_output=True, text=True, env=btn_env)
        self.assertEqual(res_nobtn.returncode, 0, res_nobtn.stderr)
        self.assertNotIn("reply_markup=", curl_log.read_text(encoding="utf-8"))

        # Failure goes strictly to admin chat, never public channel
        curl_log.write_text("", encoding="utf-8")
        env["JOB_STATUS"] = "failure"
        env["ERROR_EXCERPT"] = "modpost: undefined symbol"
        res_fail = subprocess.run(["bash", str(NOTIFY_LKM_SH)], capture_output=True, text=True, env=env)
        self.assertEqual(res_fail.returncode, 0, res_fail.stderr)
        fail_calls = [c for c in curl_log.read_text(encoding="utf-8").split("---\n") if c.strip()]
        self.assertTrue(all("chat_id=777" in c for c in fail_calls))
        self.assertFalse(any("chat_id=-100999" in c for c in fail_calls))

    def test_lkm_hardening_deps_git_config_abs_path_debug_skip_and_topic_dedup(self) -> None:
        wf_text = (ROOT / ".github" / "workflows" / "build-aospa-lkm.yml").read_text(encoding="utf-8")
        for pkg in ("bison", "flex", "libssl-dev", "libelf-dev", "kmod", "device-tree-compiler"):
            self.assertIn(pkg, wf_text)
        self.assertIn("git config --global user.name", wf_text)
        self.assertIn("rm -rf kernel_platform/clang", wf_text)

        # lkm_release skips debug-* directories
        art = self.dir / "art2"
        (art / "debug-lkm-KernelSU-Official").mkdir(parents=True)
        (art / "debug-lkm-KernelSU-Official" / "build-output.log").write_text("log", encoding="utf-8")
        (art / "lkm-nomount-only").mkdir(parents=True)
        (art / "lkm-nomount-only" / "NoMount-marble-calcite-v2.0.zip").write_bytes(b"PK\x03\x04nm")
        (art / "lkm-nomount-only" / "build-info.txt").write_text("NoMount tag: v2.0\n", encoding="utf-8")
        assets = lkm_release.prepare_lkm_release(
            artifacts_dir=art,
            release_dir=self.dir / "rel2",
            notes_file=self.dir / "notes2.md",
            source_branch="calcite",
            run_number="8",
        )
        self.assertEqual(assets, ["NoMount-marble-calcite-v2.0.zip"])
        self.assertTrue((self.dir / "rel2" / "SHA256SUMS.txt").is_file())

        # repack returns absolute NOMOUNT_MODULE_ZIP path
        upstream = self.dir / "up2.zip"
        with zipfile.ZipFile(upstream, "w") as zf:
            zf.writestr("module.prop", "id=nomount\nversion=v2.0\n")
            zf.writestr("customize.sh", "#!/system/bin/sh\n")
        ko = self.dir / "nm2.ko"
        ko.write_bytes(b"\x7fELFdata")
        meta = lkm_repack_nomount.repack_nomount(
            nomount_ko=ko,
            out_zip=self.dir / "out2.zip",
            source_branch="calcite",
            upstream_zip=upstream,
            config_file=CONFIG_FILE,
        )
        self.assertTrue(Path(meta["NOMOUNT_MODULE_ZIP"]).is_absolute())

    def test_notify_lkm_telegram_silent_auto_pin_opt_out_and_draft_guard(self) -> None:
        stub_bin = self.dir / "bin_pin"
        stub_bin.mkdir()
        args_log = self.dir / "pin_args.log"
        stdin_log = self.dir / "pin_stdin.log"
        curl_stub = stub_bin / "curl"
        curl_stub.write_text(
            "#!/bin/sh\n"
            f'printf "%s\\n---\\n" "$*" >> "{args_log}"\n'
            f'cat >> "{stdin_log}"\n'
            'out=""\n'
            'prev=""\n'
            'for a in "$@"; do\n'
            '  if [ "$prev" = "-o" ]; then out="$a"; prev=""; continue; fi\n'
            '  prev="$a"\n'
            'done\n'
            'if [ -n "$out" ]; then printf \'{"ok":true,"result":{"message_id":4242}}\' > "$out"; fi\n'
            'echo \'{"ok":true,"result":{"message_id":4242}}\'\n',
            encoding="utf-8",
        )
        curl_stub.chmod(0o755)

        ksu_zip = self.dir / "ksu-pin.zip"
        ksu_zip.write_bytes(b"zip1")

        def run_notify(**overrides: str) -> tuple[str, str]:
            args_log.write_text("", encoding="utf-8")
            stdin_log.write_text("", encoding="utf-8")
            env = dict(os.environ)
            env.update(
                {
                    "PATH": f"{stub_bin}:{env.get('PATH', '')}",
                    "TELEGRAM_BOT_TOKEN": "999:SECRET_TOKEN",
                    "TELEGRAM_CHAT_ID": "-100999",
                    "TELEGRAM_ADMIN_CHAT_ID": "777",
                    "JOB_STATUS": "success",
                    "SOURCE_BRANCH": "calcite",
                    "KSU_VARIANT": "KernelSU-Official",
                    "INCLUDE_KSU": "true",
                    "INCLUDE_NOMOUNT": "false",
                    "KSU_BUNDLE_ZIP": str(ksu_zip),
                    "RUN_NUMBER": "11",
                    "RUN_URL": "https://github.com/tekocheng/kernel-builder/actions/runs/11",
                }
            )
            env.update(overrides)
            res = subprocess.run(["bash", str(NOTIFY_LKM_SH)], capture_output=True, text=True, env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            return args_log.read_text(encoding="utf-8"), stdin_log.read_text(encoding="utf-8")

        # 1. Default public release: silent pin on public channel, token never in argv, never pin admin DM
        a1, s1 = run_notify()
        self.assertNotIn("999:SECRET_TOKEN", a1)
        self.assertIn("pinChatMessage", s1)
        pin_calls = [c for c in a1.split("---\n") if "message_id=4242" in c]
        self.assertEqual(len(pin_calls), 1, a1)
        self.assertIn("chat_id=-100999", pin_calls[0])
        self.assertIn("disable_notification=true", pin_calls[0])

        # 2. Opt-out via TELEGRAM_AUTO_PIN=false
        a2, s2 = run_notify(TELEGRAM_AUTO_PIN="false")
        self.assertNotIn("pinChatMessage", s2)
        self.assertNotIn("message_id=4242", a2)

        # 3. Draft release must NOT auto-pin in public channel
        a3, s3 = run_notify(DRAFT_RELEASE="true")
        self.assertNotIn("pinChatMessage", s3)
        self.assertNotIn("message_id=4242", a3)

        # 4. NOMOUNT_RELEASE_TAG fallback when NOMOUNT_TAG is empty
        nm_zip = self.dir / "nm-fb.zip"
        nm_zip.write_bytes(b"zip2")
        a4, _ = run_notify(
            INCLUDE_KSU="false",
            INCLUDE_NOMOUNT="true",
            NOMOUNT_TAG="",
            NOMOUNT_RELEASE_TAG="v2.5",
            NOMOUNT_ZIP_PATH=str(nm_zip),
        )
        self.assertIn("v2.5", a4)

    def test_lkm_audit_marker_prune_group_and_unix_zip_attrs(self) -> None:
        import stat
        from scripts import diff_release_audit, prune_releases

        art = self.dir / "art_audit"
        (art / "lkm-KernelSU-Official").mkdir(parents=True)
        (art / "lkm-KernelSU-Official" / "kernelsu.ko").write_bytes(b"\x7fELFdata")
        (art / "lkm-KernelSU-Official" / "build-info.txt").write_text(
            "KernelSU variant: KernelSU-Official\nKernelSU version: 32400\nKernel: 4512be1ce87f1234567890\n",
            encoding="utf-8",
        )
        notes = self.dir / "notes_audit.md"
        lkm_release.prepare_lkm_release(
            artifacts_dir=art,
            release_dir=self.dir / "rel_audit",
            notes_file=notes,
            source_branch="calcite",
            run_number="12",
        )
        body = notes.read_text(encoding="utf-8")
        parsed = diff_release_audit.parse_audit_marker(body)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["source"], "aospa-lkm")
        self.assertEqual(parsed["device"], "marble")
        self.assertEqual(parsed["kernel_commit"], "4512be1ce87f1234567890")
        grp = prune_releases.classify_release_group({"tag_name": "lkm-calcite-r12", "body": body, "assets": []})
        self.assertEqual(grp, "marble/aospa-lkm")

        # Legacy LKM release without marker also classifies as marble/aospa-lkm (never marble/aospa-shadedark)
        grp_legacy = prune_releases.classify_release_group({"tag_name": "lkm-calcite-r9", "body": "", "assets": []})
        self.assertEqual(grp_legacy, "marble/aospa-lkm")

        # Repacked NoMount ZIP sets Unix create_system=3 and S_IFREG mode bits
        upstream = self.dir / "up_unix.zip"
        with zipfile.ZipFile(upstream, "w") as zf:
            zf.writestr("module.prop", "id=nomount\nversion=v2.0\n")
            zi = zipfile.ZipInfo("customize.sh")
            zi.create_system = 3
            zi.external_attr = (stat.S_IFREG | 0o755) << 16
            zf.writestr(zi, "#!/system/bin/sh\n")
        ko = self.dir / "nm_unix.ko"
        ko.write_bytes(b"\x7fELFdata")
        out_zip = self.dir / "out_unix.zip"
        lkm_repack_nomount.repack_nomount(
            nomount_ko=ko,
            out_zip=out_zip,
            source_branch="calcite",
            upstream_zip=upstream,
            config_file=CONFIG_FILE,
        )
        with zipfile.ZipFile(out_zip, "r") as zf:
            info = zf.getinfo("customize.sh")
            self.assertEqual(info.create_system, 3)
            mode = info.external_attr >> 16
            self.assertTrue(stat.S_ISREG(mode))
            self.assertEqual(mode & 0o777, 0o755)

    def test_notify_lkm_promote_only_sends_zips_to_admin_only_with_promote_button(self) -> None:
        import stat
        bin_dir = self.dir / "bin"
        bin_dir.mkdir(exist_ok=True)
        curl_log = self.dir / "lkm-curl.log"
        curl_stub = bin_dir / "curl"
        curl_stub.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "%s\\n" "$@" >> "{curl_log}"\n'
            'echo "---" >> "' + str(curl_log) + '"\n'
            "cat >/dev/null || true\n"
            "exit 0\n",
            encoding="utf-8",
        )
        curl_stub.chmod(curl_stub.stat().st_mode | stat.S_IXUSR)
        ksu_zip = self.dir / "kernelsu-lkm-KernelSU-Official-calcite.zip"
        nm_zip = self.dir / "NoMount-marble-calcite-v2.3.1.zip"
        ksu_zip.write_bytes(b"PK\x03\x04ksu")
        nm_zip.write_bytes(b"PK\x03\x04nm")
        env = dict(os.environ)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        env.update(
            {
                "TELEGRAM_BOT_TOKEN": "123:TOK",
                "TELEGRAM_CHAT_ID": "@publicchannel",
                "TELEGRAM_ADMIN_CHAT_ID": "999ADMIN",
                "TELEGRAM_PROMOTE_ONLY": "true",
                "RELEASE_TAG": "lkm-calcite-r9",
                "JOB_STATUS": "success",
                "SOURCE_BRANCH": "calcite",
                "KSU_VARIANT": "KernelSU-Official",
                "INCLUDE_KSU": "true",
                "INCLUDE_NOMOUNT": "true",
                "KSU_BUNDLE_ZIP": str(ksu_zip),
                "NOMOUNT_ZIP_PATH": str(nm_zip),
                "RUN_NUMBER": "9",
                "RUN_URL": "https://github.com/tekocheng/kernel-builder/actions/runs/9",
            }
        )
        res = subprocess.run(
            ["bash", str(ROOT / "scripts" / "notify_lkm_telegram.sh")],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        log = curl_log.read_text(encoding="utf-8")
        self.assertNotIn("@publicchannel", log, "Promote-only LKM must never touch public channel")
        self.assertIn("chat_id=999ADMIN", log)
        self.assertIn("Promote to Public", log)
        self.assertIn("promote:ask:lkm-calcite-r9", log)

    def test_lkm_build_script_get_trees_rev_handles_leading_dash_printf(self) -> None:
        script = (ROOT / "lkm" / "build.sh").read_text(encoding="utf-8")
        self.assertIn("printf -- '-%s-m%s-d%s'", script)
        # Execute the extracted get_trees_rev() against 3 tiny git repos to verify runtime output.
        for name in ("sm8450", "sm8450-modules", "sm8450-devicetrees"):
            d = self.dir / "kp" / name
            d.mkdir(parents=True)
            subprocess.run(["git", "init", "-q"], cwd=d, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=d, check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=d, check=True)
            (d / "f").write_text(name, encoding="utf-8")
            subprocess.run(["git", "add", "f"], cwd=d, check=True)
            subprocess.run(["git", "commit", "-qm", "init"], cwd=d, check=True)
        lines = script.splitlines()
        start = next(i for i, ln in enumerate(lines) if ln.startswith("get_trees_rev()"))
        end = lines.index("}", start) + 1
        cmd = (
            'MODULES_REPO="sm8450-modules"; DT_REPO="sm8450-devicetrees"; '
            + "\n".join(lines[start:end])
            + "\nget_trees_rev\n"
        )
        res = subprocess.run(["bash", "-euo", "pipefail", "-c", cmd], cwd=self.dir / "kp" / "sm8450", capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertRegex(res.stdout.strip(), r"^-[0-9a-f]{10}-m[0-9a-f]{8}-d[0-9a-f]{8}$")

    def test_lkm_release_handles_flat_single_artifact_dir_and_writes_meta_json(self) -> None:
        # Simulate actions/download-artifact extracting a single artifact flat into artifacts/
        art = self.dir / "flat_artifacts"
        art.mkdir(parents=True)
        (art / "kernelsu.ko").write_bytes(b"\x7fELFflatksu")
        (art / "nomount.ko").write_bytes(b"\x7fELFflatnm")
        (art / "NoMount-marble-calcite-v2.4.zip").write_bytes(b"PK\x03\x04nmzip")
        (art / "build-info.txt").write_text(
            "KernelSU variant: KernelSU-Official\n"
            "KernelSU version: 32500\n"
            "Vermagic: 5.10.272-calcite-deadbeef01 SMP\n"
            "Kernel: deadbeef0123456789\n"
            "NoMount tag: v2.4\n"
            "Module LKM: lkm/nomount-android12-5.10.ko\n",
            encoding="utf-8",
        )
        rel_dir = self.dir / "flat_rel"
        notes = self.dir / "flat_notes.md"
        meta_out = self.dir / "lkm-release-meta.json"
        assets = lkm_release.prepare_lkm_release(
            artifacts_dir=art,
            release_dir=rel_dir,
            notes_file=notes,
            source_branch="calcite",
            run_number="2",
            meta_out=meta_out,
        )
        self.assertIn("kernelsu-lkm-KernelSU-Official-calcite.zip", assets)
        self.assertIn("NoMount-marble-calcite-v2.4.zip", assets)
        self.assertTrue((rel_dir / "SHA256SUMS.txt").is_file())
        meta = json.loads(meta_out.read_text(encoding="utf-8"))
        self.assertEqual(meta["vermagic"], "5.10.272-calcite-deadbeef01 SMP")
        self.assertEqual(meta["nomount_zip"], "NoMount-marble-calcite-v2.4.zip")
        self.assertEqual(len(meta["variants"]), 1)
        self.assertEqual(meta["variants"][0]["variant"], "KernelSU-Official")
        self.assertEqual(meta["variants"][0]["version"], "32500")

    def test_notify_lkm_release_meta_mode_sends_all_zips_and_single_promote_button(self) -> None:
        import stat

        art = self.dir / "multi_art"
        for var, ver in (("KernelSU-Official", "32400"), ("KernelSU-Next", "33100")):
            d = art / f"lkm-{var}"
            d.mkdir(parents=True)
            (d / "kernelsu.ko").write_bytes(b"\x7fELF" + var.encode())
            (d / "nomount.ko").write_bytes(b"\x7fELFnm")
            (d / "NoMount-marble-calcite-v2.4.zip").write_bytes(b"PK\x03\x04nmzip")
            (d / "build-info.txt").write_text(
                f"KernelSU variant: {var}\n"
                f"KernelSU version: {ver}\n"
                "Vermagic: 5.10.272-calcite-abc1234567 SMP\n"
                "NoMount tag: v2.4\n"
                "Module LKM: lkm/nomount-android12-5.10.ko\n",
                encoding="utf-8",
            )
        rel_dir = self.dir / "multi_rel"
        meta_out = self.dir / "multi_meta.json"
        lkm_release.prepare_lkm_release(
            artifacts_dir=art,
            release_dir=rel_dir,
            notes_file=self.dir / "multi_notes.md",
            source_branch="calcite",
            run_number="2",
            meta_out=meta_out,
        )

        bin_dir = self.dir / "bin_meta"
        bin_dir.mkdir(exist_ok=True)
        curl_log = self.dir / "meta-curl.log"
        curl_stub = bin_dir / "curl"
        curl_stub.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "%s\\n" "$@" >> "{curl_log}"\n'
            f'echo "---" >> "{curl_log}"\n'
            "cat >/dev/null || true\n"
            "exit 0\n",
            encoding="utf-8",
        )
        curl_stub.chmod(curl_stub.stat().st_mode | stat.S_IXUSR)

        env = dict(os.environ)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        env.update(
            {
                "TELEGRAM_BOT_TOKEN": "123:TOK",
                "TELEGRAM_CHAT_ID": "@publicchannel",
                "TELEGRAM_ADMIN_CHAT_ID": "999ADMIN",
                "TELEGRAM_PROMOTE_ONLY": "true",
                "RELEASE_TAG": "lkm-calcite-r2",
                "RELEASE_META_JSON": str(meta_out),
                "RELEASE_ASSETS_DIR": str(rel_dir),
                "STAGE_LABEL": "Release",
                "JOB_STATUS": "success",
                "SOURCE_BRANCH": "calcite",
                "KSU_VARIANT": "All",
                "INCLUDE_NOMOUNT": "true",
                "RUN_NUMBER": "2",
                "RUN_URL": "https://github.com/tekocheng/kernel-builder/actions/runs/2",
            }
        )
        res = subprocess.run(["bash", str(NOTIFY_LKM_SH)], capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = [c for c in curl_log.read_text(encoding="utf-8").split("---\n") if c.strip()]
        # 2 KernelSU bundles + 1 deduplicated NoMount ZIP = 3 document calls
        self.assertEqual(len(calls), 3, calls)
        self.assertNotIn("@publicchannel", "\n".join(calls))
        # Promote button must appear ONLY once, on the final message
        promote_calls = [c for c in calls if "promote:ask:lkm-calcite-r2" in c]
        self.assertEqual(len(promote_calls), 1)
        self.assertIn("NoMount-marble-calcite-v2.4.zip", promote_calls[0])
        self.assertIn("kernelsu-lkm-KernelSU-Official-calcite.zip", "\n".join(calls))
        self.assertIn("kernelsu-lkm-KernelSU-Next-calcite.zip", "\n".join(calls))

        # Release failure sends Release Failed to admin only, never Promote to Public
        curl_log.write_text("", encoding="utf-8")
        env["JOB_STATUS"] = "failure"
        res_fail = subprocess.run(["bash", str(NOTIFY_LKM_SH)], capture_output=True, text=True, env=env)
        self.assertEqual(res_fail.returncode, 0, res_fail.stderr)
        fail_txt = curl_log.read_text(encoding="utf-8")
        self.assertIn("Release Failed", fail_txt)
        self.assertNotIn("Promote to Public", fail_txt)
        self.assertNotIn("@publicchannel", fail_txt)

    def test_lkm_workflow_hardens_artifact_download_and_notifies_after_publish(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "build-aospa-lkm.yml").read_text(encoding="utf-8")
        build_part, release_part = wf.split("\n  release:\n", 1)
        # Build job must only notify Telegram on failure/cancellation (never premature Promote button)
        self.assertIn("if: ${{ failure() || cancelled() }}", build_part)
        self.assertNotIn("TELEGRAM_PROMOTE_ONLY", build_part)
        # Release job must specify actions: read, merge-multiple: false, gh run download fallback,
        # and run Notify Telegram AFTER Publish GitHub Release
        self.assertIn("actions: read", release_part)
        self.assertIn("merge-multiple: false", release_part)
        self.assertIn("gh run download", release_part)
        pub_idx = release_part.index("Publish GitHub Release")
        notify_idx = release_part.index("Notify Telegram")
        self.assertGreater(notify_idx, pub_idx, "Notify Telegram must run after Publish GitHub Release")
        self.assertIn('title="AOSPA Marble LKM (${SOURCE_BRANCH} | ${KSU_VARIANT})"', release_part)
        self.assertNotIn("| r${RUN_NUMBER}", release_part)

    def test_prepare_matrix_resolves_branch_specific_clang_toolchain(self) -> None:
        cases = [
            ("vauxite", "clang-r510928", "android15-release"),
            ("calcite", "clang-r596125", "main-kernel"),
            ("beryl", "clang-r596125", "main-kernel"),
            ("", "clang-r596125", "main-kernel"),
        ]
        for branch, expected_dir, expected_branch in cases:
            out_file = self.dir / f"matrix_{branch or 'default'}.out"
            env = dict(os.environ)
            env.update(
                {
                    "GITHUB_OUTPUT": str(out_file),
                    "SOURCE_BRANCH": branch,
                    "KSU_VARIANT": "KernelSU-Next",
                    "INCLUDE_NOMOUNT": "true",
                }
            )
            res = subprocess.run(
                ["bash", str(AOSPA_LKM_SH), "prepare-matrix"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            out = dict(
                line.split("=", 1)
                for line in out_file.read_text(encoding="utf-8").splitlines()
                if "=" in line
            )
            self.assertEqual(out.get("clang_dir"), expected_dir, f"branch={branch!r}")
            self.assertEqual(out.get("clang_branch"), expected_branch, f"branch={branch!r}")

    def test_lkm_workflow_and_scripts_guard_vauxite_toolchain_and_sys_regs(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "build-aospa-lkm.yml").read_text(encoding="utf-8")
        self.assertIn("clang_dir: ${{ steps.matrix.outputs.clang_dir }}", wf)
        self.assertIn("clang_branch: ${{ steps.matrix.outputs.clang_branch }}", wf)
        self.assertIn("SOURCE_BRANCH: ${{ inputs.source_branch }}", wf)
        self.assertIn("CLANG_DIR: ${{ needs.prepare.outputs.clang_dir }}", wf)
        self.assertIn("CLANG_BRANCH: ${{ needs.prepare.outputs.clang_branch }}", wf)
        self.assertIn('-b "${CLANG_BRANCH}"', wf)
        self.assertNotIn("CLANG_DIR: clang-r596125", wf)

        build_sh = (ROOT / "lkm" / "build.sh").read_text(encoding="utf-8")
        self.assertIn("-Werror=unknown-warning-option", build_sh)
        self.assertIn("-Wno-error=uninitialized-const-pointer", build_sh)
        syntax = subprocess.run(["bash", "-n", str(ROOT / "lkm" / "build.sh")], capture_output=True, text=True)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        aospa_sh = AOSPA_LKM_SH.read_text(encoding="utf-8")
        self.assertIn("rm -rf KernelSU KernelSU-Next drivers/kernelsu", aospa_sh)

    def test_ksu_version_tag_flows_to_zip_release_title_notes_and_telegram(self) -> None:
        import stat

        # 1. setup-ksu detects exact version tag (v3.3.2) and writes KSU_TAG to GITHUB_ENV
        kdir = self.dir / "ksu_tag_kernel"
        kdir.mkdir()
        ksu_origin = self.dir / "ksu_origin"
        ksu_origin.mkdir()
        subprocess.run(["git", "-C", str(ksu_origin), "init", "-b", "main"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(ksu_origin), "config", "user.name", "t"], check=True)
        subprocess.run(["git", "-C", str(ksu_origin), "config", "user.email", "t@e"], check=True)
        (ksu_origin / "kernel").mkdir()
        (ksu_origin / "kernel" / "Kconfig").write_text("config KSU\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(ksu_origin), "add", "."], check=True)
        subprocess.run(["git", "-C", str(ksu_origin), "commit", "-m", "v3.3.2"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(ksu_origin), "tag", "v3.3.2"], check=True)

        fake_setup = self.dir / "fake_setup.sh"
        fake_setup.write_text(
            f"#!/usr/bin/env bash\nset -euo pipefail\ngit clone -q '{ksu_origin}' KernelSU\ngit -C KernelSU checkout -q \"$1\"\n",
            encoding="utf-8",
        )
        fake_setup.chmod(0o755)
        gh_env = self.dir / "ksu_tag.env"
        env = dict(os.environ)
        env.update(
            {
                "KERNEL_TREE": str(kdir),
                "KSU_REPO": "tiann/KernelSU",
                "KSU_BRANCH": "main",
                "KSU_REF_OVERRIDE": "v3.3.2",
                "SETUP_SCRIPT_PATH": str(fake_setup),
                "GITHUB_ENV": str(gh_env),
            }
        )
        res = subprocess.run(["bash", str(AOSPA_LKM_SH), "setup-ksu"], capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        env_map = dict(line.split("=", 1) for line in gh_env.read_text(encoding="utf-8").splitlines() if "=" in line)
        self.assertEqual(env_map.get("KSU_TAG"), "v3.3.2")

        # 2. lkm_release includes tag in ZIP name, release title, release notes, and meta JSON
        art = self.dir / "tagged_art" / "lkm-KernelSU-Official"
        art.mkdir(parents=True)
        (art / "kernelsu.ko").write_bytes(b"\x7fELFksu")
        (art / "NoMount-marble-calcite-v2.3.1.zip").write_bytes(b"PK\x03\x04nm")
        (art / "build-info.txt").write_text(
            "KernelSU variant: KernelSU-Official\n"
            "KernelSU tag: v3.3.2\n"
            "KernelSU version: 32767\n"
            "Vermagic: 5.10.272-calcite-4512be1ce8 SMP\n"
            "NoMount tag: v2.3.1\n"
            "Module LKM: lkm/nomount-android12-5.10.ko\n",
            encoding="utf-8",
        )
        rel_dir = self.dir / "tagged_rel"
        notes = self.dir / "tagged_notes.md"
        meta_out = self.dir / "tagged_meta.json"
        assets = lkm_release.prepare_lkm_release(
            artifacts_dir=self.dir / "tagged_art",
            release_dir=rel_dir,
            notes_file=notes,
            source_branch="calcite",
            run_number="7",
            meta_out=meta_out,
        )
        self.assertIn("kernelsu-lkm-KernelSU-Official-calcite-v3.3.2.zip", assets)
        meta = json.loads(meta_out.read_text(encoding="utf-8"))
        self.assertEqual(meta["release_title"], "AOSPA Marble LKM (calcite | KernelSU-Official v3.3.2)")
        self.assertEqual(meta["variants"][0]["tag"], "v3.3.2")
        notes_txt = notes.read_text(encoding="utf-8")
        self.assertIn("- **KernelSU:** `KernelSU-Official v3.3.2` (`32767`)", notes_txt)
        self.assertIn("`v3.3.2 (32767)`", notes_txt)

        # 3. notify_lkm_telegram.sh includes v3.3.2 in Telegram caption
        bin_dir = self.dir / "bin_tag"
        bin_dir.mkdir(exist_ok=True)
        curl_log = self.dir / "tag-curl.log"
        curl_stub = bin_dir / "curl"
        curl_stub.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "%s\\n" "$@" >> "{curl_log}"\n'
            f'echo "---" >> "{curl_log}"\n'
            "cat >/dev/null || true\n"
            "exit 0\n",
            encoding="utf-8",
        )
        curl_stub.chmod(curl_stub.stat().st_mode | stat.S_IXUSR)
        tg_env = dict(os.environ)
        tg_env["PATH"] = f"{bin_dir}:{tg_env.get('PATH', '')}"
        tg_env.update(
            {
                "TELEGRAM_BOT_TOKEN": "123:TOK",
                "TELEGRAM_CHAT_ID": "@publicchannel",
                "RELEASE_TAG": "lkm-calcite-r7",
                "RELEASE_META_JSON": str(meta_out),
                "RELEASE_ASSETS_DIR": str(rel_dir),
                "JOB_STATUS": "success",
                "SOURCE_BRANCH": "calcite",
                "KSU_VARIANT": "KernelSU-Official",
                "INCLUDE_NOMOUNT": "true",
                "RUN_NUMBER": "7",
            }
        )
        res_tg = subprocess.run(["bash", str(NOTIFY_LKM_SH)], capture_output=True, text=True, env=tg_env)
        self.assertEqual(res_tg.returncode, 0, res_tg.stderr)
        tg_log = curl_log.read_text(encoding="utf-8")
        self.assertIn("v3.3.2", tg_log)
        self.assertIn("kernelsu-lkm-KernelSU-Official-calcite-v3.3.2.zip", tg_log)

        # 4. build-aospa-lkm.yml reads release_title from lkm-release-meta.json and uses prepare-build-script
        wf = (ROOT / ".github" / "workflows" / "build-aospa-lkm.yml").read_text(encoding="utf-8")
        self.assertIn("lkm-release-meta.json", wf)
        self.assertIn("release_title", wf)
        self.assertIn("prepare-build-script", wf)

    def test_prepare_build_script_detects_android12_kmi_and_guards_modpost(self) -> None:
        ktree = self.dir / "sm8450"
        (ktree / "scripts" / "mod").mkdir(parents=True)
        # 1. Simulate post-832e6132d0 & post-ad050a7306 upstream AOSPA tree (-android12-$BRANCH + no kernelsu check_exports bypass)
        (ktree / "build.sh").write_text(
            'scripts/config --file out/.config \\\n'
            '    --set-str LOCALVERSION "-android12-$BRANCH" \\\n'
            '    -d LOCALVERSION_AUTO\n',
            encoding="utf-8",
        )
        modpost_c = ktree / "scripts" / "mod" / "modpost.c"
        modpost_c.write_text(
            "static void check_exports(struct module *mod)\n"
            "{\n"
            "\tstruct symbol *s, *exp;\n\n"
            "\tfor (s = mod->unres; s; s = s->next) {\n"
            "\t}\n"
            "}\n",
            encoding="utf-8",
        )

        res = self._run_lkm(
            "prepare-build-script",
            {"SOURCE_BRANCH": "calcite", "KERNEL_TREE": str(ktree)},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        stamped = (ktree / "build.sh").read_text(encoding="utf-8")
        self.assertIn('KERNEL_NAME="calcite"', stamped)
        self.assertIn('KMI_PREFIX="android12"', stamped)
        self.assertTrue((ktree / "scripts" / "setlocalversion").is_file())
        patched_modpost = modpost_c.read_text(encoding="utf-8")
        self.assertIn('strstr(mod->name, "kernelsu") || strstr(mod->name, "nomount")', patched_modpost)

        # Idempotent second run must not duplicate guard
        res_again = self._run_lkm(
            "prepare-build-script",
            {"SOURCE_BRANCH": "calcite", "KERNEL_TREE": str(ktree)},
        )
        self.assertEqual(res_again.returncode, 0, res_again.stderr)
        self.assertEqual(modpost_c.read_text(encoding="utf-8").count('strstr(mod->name, "kernelsu")'), 1)

        # 2. Pre-832e6132d0 commit (no -android12- in upstream build.sh) leaves KMI_PREFIX empty
        ktree_legacy = self.dir / "sm8450_legacy"
        (ktree_legacy / "scripts" / "mod").mkdir(parents=True)
        (ktree_legacy / "build.sh").write_text(
            'scripts/config --file out/.config \\\n    --set-str LOCALVERSION "-$BRANCH"\n',
            encoding="utf-8",
        )
        res_leg = self._run_lkm(
            "prepare-build-script",
            {"SOURCE_BRANCH": "calcite", "KERNEL_TREE": str(ktree_legacy)},
        )
        self.assertEqual(res_leg.returncode, 0, res_leg.stderr)
        self.assertIn('KMI_PREFIX=""', (ktree_legacy / "build.sh").read_text(encoding="utf-8"))

        # 3. checkout-kernel-ref parses triple from 5.10.272-android12-calcite-<k>-m<m>-d<d>
        def mk_repo(name: str) -> tuple[Path, str]:
            rp = self.dir / ("tri_" + name)
            rp.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=rp, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.test"], cwd=rp, check=True)
            subprocess.run(["git", "config", "user.name", "T"], cwd=rp, check=True)
            (rp / "f").write_text("1\n", encoding="utf-8")
            subprocess.run(["git", "add", "f"], cwd=rp, check=True)
            subprocess.run(["git", "commit", "-qm", "c1"], cwd=rp, check=True)
            c1 = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=rp, text=True).strip()
            (rp / "f").write_text("2\n", encoding="utf-8")
            subprocess.run(["git", "commit", "-qam", "c2"], cwd=rp, check=True)
            return rp, c1

        tk, k1 = mk_repo("k")
        tm, m1 = mk_repo("m")
        td, d1 = mk_repo("d")
        triple = f"5.10.272-android12-calcite-{k1[:10]}-m{m1[:8]}-d{d1[:8]}"
        r_tri = self._run_lkm(
            "checkout-kernel-ref",
            {"KERNEL_TREE": str(tk), "MODULES_TREE": str(tm), "DT_TREE": str(td), "KERNEL_REF": triple, "GH_API_RESOLVE": "false"},
        )
        self.assertEqual(r_tri.returncode, 0, r_tri.stderr)
        self.assertEqual(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tk, text=True).strip(), k1)
        self.assertEqual(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tm, text=True).strip(), m1)
        self.assertEqual(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=td, text=True).strip(), d1)


if __name__ == "__main__":
    unittest.main()
