"""Unit tests for upstream_risk, autobuild compare risk, and failed-run plan.env reproduce recovery."""

from __future__ import annotations

import io
import json
import sys
import unittest
from unittest import mock
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_autobuild  # noqa: E402
import dispatch_reproduce  # noqa: E402
import upstream_risk  # noqa: E402


class UpstreamRiskAndRecoveryTests(unittest.TestCase):
    def test_assess_changed_files_levels(self) -> None:
        empty = upstream_risk.assess_changed_files([])
        self.assertEqual(empty["risk"], "UNKNOWN")

        low = upstream_risk.assess_changed_files(["drivers/gpu/drm/msm/dsi.c", "drivers/input/touchscreen/goodix.c"])
        self.assertEqual(low["risk"], "LOW")
        self.assertEqual(low["total_files"], 2)

        med = upstream_risk.assess_changed_files(["mm/lru_gen.c", "drivers/misc/foo.c"])
        self.assertEqual(med["risk"], "MEDIUM")
        self.assertEqual(med["medium_files"], ["mm/lru_gen.c"])

        high = upstream_risk.assess_changed_files(["drivers/misc/foo.c", "fs/namespace.c", "scripts/mod/modpost.c"])
        self.assertEqual(high["risk"], "HIGH")
        self.assertEqual(high["high_files"], ["fs/namespace.c", "scripts/mod/modpost.c"])

    def test_assess_commit_payload_and_github_compare(self) -> None:
        payload = {"files": [{"filename": "arch/arm64/configs/vendor/marble_GKI.config"}, {"filename": "README.md"}]}
        rep = upstream_risk.assess_commit_payload(payload)
        self.assertEqual(rep["risk"], "HIGH")

        def fake_getter(url: str, **_kwargs: object) -> str:
            self.assertIn("/compare/1111...2222", url)
            return json.dumps({"ahead_by": 2, "files": [{"filename": "fs/stat.c"}]})

        cmp_rep = upstream_risk.assess_github_compare("owner/kernel", "1111", "2222", getter=fake_getter)
        self.assertEqual(cmp_rep["risk"], "HIGH")
        self.assertEqual(cmp_rep["ahead_by"], 2)

        bad_cmp = upstream_risk.assess_github_compare("owner/kernel", "1111", "1111", getter=fake_getter)
        self.assertEqual(bad_cmp["risk"], "UNKNOWN")

    def test_autobuild_records_compare_risk_when_kernel_changes(self) -> None:
        fp_calls: list[tuple[str, str, str]] = []

        def fake_compare(repo: str, prev_sha: str, cur_sha: str, **_kwargs: object) -> dict:
            fp_calls.append((repo, prev_sha, cur_sha))
            return {"risk": "HIGH", "high_files": ["fs/namespace.c"], "medium_files": [], "total_files": 1, "summary": "sensitive"}

        fake_releases = [
            {
                "id": 10,
                "tag_name": "autobuild-marble-lineage-r1",
                "published_at": "2026-12-10T00:00:00Z",
                "body": (
                    "<!-- autobuild-fingerprint:oldfp0000 -->\n"
                    '<!-- release-audit:{"entries":[],"kernel_commit":"aaaa1111","kernel_repo":"LineageOS/android_kernel_xiaomi_sm8450"} -->'
                ),
            }
        ]
        with mock.patch.object(check_autobuild, "fetch_releases", return_value=fake_releases):
            matrix, rows = check_autobuild.evaluate_autobuild_matrix(
                device_key="marble",
                sources_list=["lineage"],
                manager_key="kernelsu-next",
                susfs_choice="stable",
                repository="tekocheng/kernel-builder",
                state_resolver=lambda **_kw: {
                    "kernel_sha": "deadbeef2222",
                    "manager": "kernelsu-next",
                    "manager_sha": "1111",
                    "susfs": "stable",
                    "susfs_sha": "2222",
                    "fingerprint": "newfp1234",
                },
                compare_risk_fn=fake_compare,
            )
        self.assertEqual(len(matrix), 1)
        self.assertEqual(rows[0]["risk"]["risk"], "HIGH")
        self.assertEqual(fp_calls, [("LineageOS/android_kernel_xiaomi_sm8450", "aaaa1111", "deadbeef2222")])

    def test_dispatch_reproduce_recovers_from_plan_env_and_applies_lto_nomount_overrides(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "plan.env",
                "DEVICE='marble'\n"
                "SOURCE_KEY='aospa-shadedark'\n"
                "MANAGER_LIST='kernelsu,kernelsu-next'\n"
                "SUSFS_REQUESTED='true'\n"
                "SUSFS_REF='cfa08c38'\n"
                "ENABLE_NOMOUNT='true'\n"
                "NOMOUNT_REF='v2.3.1'\n"
                "LTO='full'\n"
                "BUILD_SCOPE='image-only'\n",
            )
        zip_bytes = buf.getvalue()

        def fake_getter(url: str, **_kwargs: object) -> bytes:
            if "/artifacts?" in url:
                return json.dumps(
                    {
                        "artifacts": [
                            {
                                "name": "kernel-marble-aospa",
                                "expired": False,
                                "archive_download_url": "https://api.github.com/repos/o/r/actions/artifacts/1/zip",
                            }
                        ]
                    }
                ).encode("utf-8")
            if "/artifacts/1/zip" in url:
                return zip_bytes
            if url.endswith("/actions/runs/555"):
                return json.dumps({"path": ".github/workflows/build-aospa.yml"}).encode("utf-8")
            raise AssertionError(f"Unexpected URL: {url}")

        items = dispatch_reproduce.load_from_run_id("tekocheng/kernel-builder", "555", getter=fake_getter)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["workflow"], "build-aospa.yml")
        self.assertEqual(items[0]["inputs"]["lto"], "full")
        self.assertEqual(items[0]["inputs"]["nomount"], "stable")

        resolved, warnings = dispatch_reproduce.filter_and_apply_overrides(
            items[0]["workflow"],
            items[0]["inputs"],
            override_lto="thin",
            override_nomount="none",
            override_susfs="stable",
        )
        self.assertEqual(warnings, [])
        self.assertEqual(resolved["lto"], "thin")
        self.assertEqual(resolved["nomount"], "none")
        self.assertEqual(resolved["susfs"], "stable")
        self.assertEqual(resolved["build_kernelsu"], "true")
        self.assertEqual(resolved["build_kernelsu_next"], "true")


if __name__ == "__main__":
    unittest.main()
