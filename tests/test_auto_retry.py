#!/usr/bin/env python3
"""Unit tests for scripts/auto_retry_run.py and .github/workflows/auto-retry.yml."""

from __future__ import annotations

import io
import json
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys

sys.path.insert(0, str(ROOT / "scripts"))
import auto_retry_run as arr  # noqa: E402


class AutoRetryTests(unittest.TestCase):
    def _make_getter(self, responses: dict[str, object]):
        def getter(url: str, **_kw: object) -> bytes | str:
            for key, val in responses.items():
                if key in url:
                    if isinstance(val, (bytes, str)):
                        return val
                    return json.dumps(val)
            raise AssertionError(f"Unexpected URL: {url}")

        return getter

    def test_reruns_failed_jobs_on_runner_lost_communication(self) -> None:
        responses = {
            "/actions/runs/9001/jobs": {
                "jobs": [{"id": 501, "name": "Build AOSPA (kernelsu)", "conclusion": "failure", "steps": []}]
            },
            "/check-runs/501/annotations": [
                {"message": "The hosted runner lost communication with the server. Anything in your workflow..."}
            ],
            "/actions/runs/9001/artifacts": {"artifacts": []},
            "/actions/runs/9001": {
                "id": 9001,
                "run_number": 27,
                "name": "Build Kernel AOSPA",
                "path": ".github/workflows/build-aospa.yml",
                "conclusion": "failure",
                "run_attempt": 1,
                "head_branch": "main",
                "html_url": "https://github.com/o/r/actions/runs/9001",
            },
        }
        posted: list[tuple[str, dict | None]] = []

        def fake_post(url: str, *, token: str = "", payload=None, **_kw):
            posted.append((url, payload))
            return 201, ""

        rep = arr.evaluate_and_retry(
            "o/r", "9001", token="tok", getter=self._make_getter(responses), poster=fake_post
        )
        self.assertEqual(rep["action"], "rerun-failed-jobs")
        self.assertEqual(len(posted), 1)
        self.assertTrue(posted[0][0].endswith("/actions/runs/9001/rerun-failed-jobs"))
        md = arr.render_step_summary(rep)
        self.assertIn("rerun-failed-jobs", md)
        self.assertIn("lost communication", md)

    def test_skips_normal_compile_failure_and_second_attempt(self) -> None:
        responses = {
            "/actions/runs/9002/jobs": {
                "jobs": [
                    {
                        "id": 502,
                        "name": "Build AOSPA",
                        "conclusion": "failure",
                        "steps": [{"name": "Build kernel", "status": "completed", "conclusion": "failure"}],
                    }
                ]
            },
            "/check-runs/502/annotations": [{"message": "drivers/misc/ntsync.c: error: implicit declaration"}],
            "/actions/runs/9002": {
                "id": 9002,
                "run_number": 28,
                "name": "Build Kernel AOSPA",
                "path": ".github/workflows/build-aospa.yml",
                "conclusion": "failure",
                "run_attempt": 1,
            },
        }
        posted: list[str] = []
        rep = arr.evaluate_and_retry(
            "o/r", "9002", getter=self._make_getter(responses), poster=lambda u, **kw: (posted.append(u) or (201, ""))
        )
        self.assertEqual(rep["action"], "skip")
        self.assertEqual(posted, [])

        # Attempt 2 must never retry even if runner crashed again.
        responses["/actions/runs/9002"]["run_attempt"] = 2
        rep2 = arr.evaluate_and_retry(
            "o/r", "9002", getter=self._make_getter(responses), poster=lambda u, **kw: (posted.append(u) or (201, ""))
        )
        self.assertEqual(rep2["action"], "skip")
        self.assertIn("limit 2", rep2["reason"])
        self.assertEqual(posted, [])

    def test_dispatches_lto_thin_fallback_when_reproduce_artifact_exists(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "reproduce.json",
                json.dumps(
                    {
                        "workflow": "build-aospa.yml",
                        "inputs": {"device": "marble", "manager": "kernelsu", "lto": "full", "susfs": "latest"},
                    }
                ),
            )
        responses = {
            "/actions/runs/9003/jobs": {
                "jobs": [
                    {
                        "id": 503,
                        "name": "Build AOSPA",
                        "conclusion": "failure",
                        "steps": [{"name": "Build kernel", "status": "in_progress", "conclusion": None}],
                    }
                ]
            },
            "/check-runs/503/annotations": [],
            "/actions/runs/9003/artifacts": {
                "artifacts": [{"expired": False, "archive_download_url": "https://example.invalid/art.zip"}]
            },
            "example.invalid/art.zip": buf.getvalue(),
            "/actions/runs/9003": {
                "id": 9003,
                "run_number": 29,
                "name": "Build Kernel AOSPA",
                "path": ".github/workflows/build-aospa.yml",
                "conclusion": "failure",
                "run_attempt": 1,
                "head_branch": "main",
            },
        }
        posted: list[tuple[str, dict | None]] = []
        rep = arr.evaluate_and_retry(
            "o/r",
            "9003",
            fallback_lto_thin=True,
            getter=self._make_getter(responses),
            poster=lambda u, payload=None, **kw: (posted.append((u, payload)) or (204, "")),
        )
        self.assertEqual(rep["action"], "dispatched-thin")
        self.assertEqual(len(posted), 1)
        self.assertTrue(posted[0][0].endswith("/actions/workflows/build-aospa.yml/dispatches"))
        assert posted[0][1] is not None
        self.assertEqual(posted[0][1]["inputs"]["lto"], "thin")

    def test_workflow_exists_and_watches_build_workflows(self) -> None:
        wf = (ROOT / ".github" / "workflows" / "auto-retry.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_run:", wf)
        for name in (
            "Build Kernel AOSPA",
            "Build AOSPA LKM",
            "Build Kernel AOSP",
            "Build Kernel Custom",
            "Build Kernel Bouquet / Melt",
            "Smart Auto-Build",
        ):
            self.assertIn(name, wf)
        self.assertIn("actions: write", wf)
        self.assertIn("checks: read", wf)
        self.assertIn("run_attempt < 2", wf)
        self.assertIn("scripts/auto_retry_run.py", wf)
        self.assertIn(
            "(github.event_name == 'workflow_dispatch' && inputs.fallback_lto_thin) || (github.event_name != 'workflow_dispatch' && vars.AUTO_RETRY_FALLBACK_THIN != 'false')",
            wf,
        )

    def test_partial_matrix_crash_uses_rerun_failed_jobs_not_succeeded_reproduce(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "reproduce.json",
                json.dumps(
                    {
                        "workflow": "build-aosp.yml",
                        "inputs": {"device": "marble", "kernel_source": "evolutionx", "build_kernelsu": "true", "lto": "full"},
                    }
                ),
            )
        responses = {
            "/actions/runs/9004/jobs": {
                "jobs": [
                    {"id": 601, "name": "Plan", "conclusion": "success", "steps": []},
                    {"id": 602, "name": "Build (kernelsu)", "conclusion": "success", "steps": []},
                    {"id": 603, "name": "Build (kernelsu-next)", "conclusion": "failure", "steps": []},
                ]
            },
            "/check-runs/603/annotations": [
                {"message": "The hosted runner lost communication with the server | pipe\nline2"}
            ],
            "/actions/runs/9004/artifacts": {
                "artifacts": [{"expired": False, "archive_download_url": "https://example.invalid/art.zip"}]
            },
            "example.invalid/art.zip": buf.getvalue(),
            "/actions/runs/9004": {
                "id": 9004,
                "run_number": 70,
                "name": "Build Kernel AOSP",
                "path": ".github/workflows/build-aosp.yml",
                "conclusion": "failure",
                "run_attempt": 1,
                "head_branch": "main",
            },
        }
        posted: list[str] = []
        rep = arr.evaluate_and_retry(
            "o/r",
            "9004",
            fallback_lto_thin=True,
            getter=self._make_getter(responses),
            poster=lambda u, **kw: (posted.append(u) or (201, "")),
        )
        # Must call rerun-failed-jobs rather than re-dispatching the already-succeeded kernelsu job
        self.assertEqual(rep["action"], "rerun-failed-jobs")
        self.assertTrue(posted[0].endswith("/actions/runs/9004/rerun-failed-jobs"))
        md = arr.render_step_summary(rep)
        self.assertIn("\\| pipe", md)

    def test_dispatches_lto_thin_fallback_from_plan_env_when_reproduce_json_missing(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "plan.env",
                "\n".join(
                    [
                        "DEVICE='marble'",
                        "SOURCE_KEY='aospa-shadedark'",
                        "MANAGER='kernelsu-next'",
                        "MANAGER_LIST='kernelsu-next'",
                        "SUSFS_REQUESTED='true'",
                        "SUSFS_REF='45a057536ddba12fd59fb583a8f5375f83be703e'",
                        "ENABLE_NOMOUNT='true'",
                        "NOMOUNT_REF='v2.3.1'",
                        "ENABLE_DROIDSPACES='true'",
                        "EXTRA_KCONFIG='ntsync, mglru'",
                        "TOOLCHAIN='android-r596125'",
                        "LTO='full'",
                        "BUILD_SCOPE='image-only'",
                        "UNAME_HASH='true'",
                    ]
                )
                + "\n",
            )
        responses = {
            "/actions/runs/9005/jobs": {
                "jobs": [
                    {
                        "id": 705,
                        "name": "Build AOSPA (kernelsu-next)",
                        "conclusion": "failure",
                        "steps": [{"name": "Build Kernel", "status": "in_progress", "conclusion": None}],
                    }
                ]
            },
            "/check-runs/705/annotations": [],
            "/actions/runs/9005/artifacts": {
                "artifacts": [{"expired": False, "archive_download_url": "https://example.invalid/plan-only.zip"}]
            },
            "example.invalid/plan-only.zip": buf.getvalue(),
            "/actions/runs/9005": {
                "id": 9005,
                "run_number": 71,
                "name": "Build Kernel AOSPA",
                "path": ".github/workflows/build-aospa.yml",
                "conclusion": "failure",
                "run_attempt": 1,
                "head_branch": "main",
            },
        }
        posted: list[tuple[str, dict | None]] = []
        rep = arr.evaluate_and_retry(
            "o/r",
            "9005",
            fallback_lto_thin=True,
            getter=self._make_getter(responses),
            poster=lambda u, payload=None, **kw: (posted.append((u, payload)) or (204, "")),
        )
        self.assertEqual(rep["action"], "dispatched-thin")
        self.assertEqual(len(posted), 1)
        assert posted[0][1] is not None
        inp = posted[0][1]["inputs"]
        self.assertEqual(inp["lto"], "thin")
        self.assertEqual(inp["build_kernelsu_next"], "true")
        self.assertEqual(inp["build_kernelsu"], "false")
        self.assertEqual(inp["susfs"], "stable")
        self.assertEqual(inp["nomount"], "stable")
        self.assertEqual(inp["droidspaces"], "true")
        self.assertEqual(inp["extra_kconfig"], "ntsync, mglru")

    def test_retries_aospa_lkm_and_transient_network_without_downgrading_lto(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "reproduce.json",
                json.dumps(
                    {
                        "workflow": "build-aospa.yml",
                        "inputs": {"device": "marble", "build_kernelsu": "true", "lto": "full"},
                    }
                ),
            )
        # 1. Transient GitLab/GitHub 502 on lto=full build must rerun-failed-jobs (never downgrade to lto=thin).
        responses_net = {
            "/actions/runs/9006/jobs": {
                "jobs": [
                    {
                        "id": 806,
                        "name": "Build AOSPA (kernelsu)",
                        "conclusion": "failure",
                        "steps": [{"name": "Prepare & Fetch", "status": "completed", "conclusion": "failure"}],
                    }
                ]
            },
            "/check-runs/806/annotations": [
                {"message": "fatal: unable to access 'https://gitlab.com/simonpunk/susfs4ksu.git/': HTTP 502 Bad Gateway"}
            ],
            "/actions/runs/9006/artifacts": {
                "artifacts": [{"expired": False, "archive_download_url": "https://example.invalid/art.zip"}]
            },
            "example.invalid/art.zip": buf.getvalue(),
            "/actions/runs/9006": {
                "id": 9006,
                "run_number": 72,
                "name": "Build Kernel AOSPA",
                "path": ".github/workflows/build-aospa.yml",
                "conclusion": "failure",
                "run_attempt": 1,
                "head_branch": "main",
            },
        }
        posted: list[str] = []
        rep = arr.evaluate_and_retry(
            "o/r",
            "9006",
            fallback_lto_thin=True,
            getter=self._make_getter(responses_net),
            poster=lambda u, **kw: (posted.append(u) or (201, "")),
        )
        self.assertEqual(rep["action"], "rerun-failed-jobs")
        self.assertTrue(posted[0].endswith("/actions/runs/9006/rerun-failed-jobs"))

        # 2. Build AOSPA LKM workflow is watched and retried on runner crash.
        responses_lkm = {
            "/actions/runs/9007/jobs": {
                "jobs": [{"id": 807, "name": "Build LKM (KernelSU-Official)", "conclusion": "failure", "steps": []}]
            },
            "/check-runs/807/annotations": [
                {"message": "The hosted runner lost communication with the server."}
            ],
            "/actions/runs/9007": {
                "id": 9007,
                "run_number": 5,
                "name": "Build AOSPA LKM",
                "path": ".github/workflows/build-aospa-lkm.yml",
                "conclusion": "failure",
                "run_attempt": 1,
                "head_branch": "main",
            },
        }
        posted_lkm: list[str] = []
        rep_lkm = arr.evaluate_and_retry(
            "o/r",
            "9007",
            getter=self._make_getter(responses_lkm),
            poster=lambda u, **kw: (posted_lkm.append(u) or (201, "")),
        )
        self.assertEqual(rep_lkm["action"], "rerun-failed-jobs")
        self.assertTrue(posted_lkm[0].endswith("/actions/runs/9007/rerun-failed-jobs"))


if __name__ == "__main__":
    unittest.main()
