"""Unit tests for the private core repository guard across all GitHub Actions workflows."""

from __future__ import annotations

import os
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FETCH_CORE = ROOT / ".github" / "actions" / "fetch-core" / "action.yml"
WORKFLOWS_DIR = ROOT / ".github" / "workflows"


def parse_workflow_jobs(text: str) -> dict[str, str]:
    """Return a mapping of job_id -> raw YAML block for every job in a workflow."""
    lines = text.splitlines(keepends=True)
    in_jobs = False
    jobs: dict[str, list[str]] = {}
    current: str | None = None
    for line in lines:
        if re.match(r"^jobs:\s*$", line):
            in_jobs = True
            continue
        if in_jobs and re.match(r"^\S", line):
            in_jobs = False
            current = None
            continue
        if not in_jobs:
            continue
        m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if m:
            current = m.group(1)
            jobs[current] = [line]
        elif current is not None:
            jobs[current].append(line)
    return {k: "".join(v) for k, v in jobs.items()}


def extract_guard_bash(action_text: str) -> str:
    """Extract the inline bash guard snippet from fetch-core/action.yml."""
    m = re.search(
        r"Enforce upstream repository and private core token.*?run:\s*\|\n(.*?)\n\s*- name: Checkout private core",
        action_text,
        re.S,
    )
    if not m:
        raise AssertionError("Could not locate guard bash snippet in fetch-core/action.yml")
    raw_lines = m.group(1).splitlines()
    non_empty = [ln for ln in raw_lines if ln.strip()]
    indent = min(len(ln) - len(ln.lstrip(" ")) for ln in non_empty)
    return "\n".join(ln[indent:] if len(ln) >= indent else "" for ln in raw_lines)


class TestPrivateCoreGuard(unittest.TestCase):
    def test_fetch_core_action_security_invariants(self) -> None:
        self.assertTrue(FETCH_CORE.is_file(), ".github/actions/fetch-core/action.yml missing")
        text = FETCH_CORE.read_text(encoding="utf-8")

        self.assertIn("default: tekocheng/kernel-builder-core", text)
        self.assertIn("default: tekocheng/kernel-builder", text)
        self.assertIn("persist-credentials: false", text)
        self.assertIn("rm -rf .private-core/.git", text)
        self.assertIn(".git/info/exclude", text)
        self.assertIn(".private-core/scripts/build.sh", text)
        # Composite actions must receive secrets via inputs, never reference secrets.* directly
        self.assertNotIn("secrets.", text)

    def test_guard_shell_blocks_forks_missing_token_and_bad_repo(self) -> None:
        guard_sh = extract_guard_bash(FETCH_CORE.read_text(encoding="utf-8"))

        def run_guard(current_repo: str, token: str, core_repo: str = "tekocheng/kernel-builder-core") -> subprocess.CompletedProcess[str]:
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "CURRENT_REPO": current_repo,
                "ALLOWED_REPO": "tekocheng/kernel-builder",
                "CORE_TOKEN": token,
                "CORE_REPO": core_repo,
            }
            return subprocess.run(["bash", "-c", guard_sh], env=env, text=True, capture_output=True, check=False)

        # 1. Fork execution must fail even if the forker set their own secret
        fork_res = run_guard("someone-else/kernel-builder", "ghp_fake_token")
        self.assertNotEqual(fork_res.returncode, 0)
        self.assertIn("Fork execution blocked", fork_res.stdout + fork_res.stderr)

        # 2. Missing CORE_REPO_TOKEN (e.g., untrusted fork PR or unconfigured repo) must fail
        missing_tok = run_guard("tekocheng/kernel-builder", "")
        self.assertNotEqual(missing_tok.returncode, 0)
        self.assertIn("Missing CORE_REPO_TOKEN", missing_tok.stdout + missing_tok.stderr)

        # 3. Malformed CORE_REPO must fail
        bad_repo = run_guard("tekocheng/kernel-builder", "ghp_valid", core_repo="bad repo; id")
        self.assertNotEqual(bad_repo.returncode, 0)
        self.assertIn("Invalid CORE_REPO", bad_repo.stdout + bad_repo.stderr)

        # 4. Authorized upstream + token + valid CORE_REPO must pass
        ok = run_guard("tekocheng/kernel-builder", "ghp_valid")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

    def test_every_job_in_every_workflow_is_guarded(self) -> None:
        wf_files = sorted(WORKFLOWS_DIR.glob("*.yml"))
        self.assertGreaterEqual(len(wf_files), 22)

        guarded_jobs = 0
        for wf in wf_files:
            text = wf.read_text(encoding="utf-8")
            jobs = parse_workflow_jobs(text)
            self.assertTrue(jobs, f"{wf.name} has no parsed jobs")
            for job_name, block in jobs.items():
                has_checkout = "uses: actions/checkout@" in block
                if has_checkout:
                    self.assertIn(
                        "uses: ./.github/actions/fetch-core",
                        block,
                        f"{wf.name}::{job_name} is missing ./.github/actions/fetch-core",
                    )
                    self.assertIn(
                        "core_token: ${{ secrets.CORE_REPO_TOKEN }}",
                        block,
                        f"{wf.name}::{job_name} must pass secrets.CORE_REPO_TOKEN to fetch-core",
                    )
                    # Guard must run before any scripts/ invocation in the same job
                    guard_pos = block.index("uses: ./.github/actions/fetch-core")
                    if "scripts/" in block:
                        script_pos = block.index("scripts/")
                        self.assertLess(
                            guard_pos,
                            script_pos,
                            f"{wf.name}::{job_name} invokes scripts/ before fetch-core",
                        )
                else:
                    self.assertIn(
                        'CURRENT_REPO: ${{ github.repository }}',
                        block,
                        f"{wf.name}::{job_name} (checkout-less) must verify github.repository",
                    )
                    self.assertIn(
                        'CORE_TOKEN: ${{ secrets.CORE_REPO_TOKEN }}',
                        block,
                        f"{wf.name}::{job_name} (checkout-less) must verify secrets.CORE_REPO_TOKEN",
                    )
                    self.assertIn(
                        "Fork execution blocked",
                        block,
                        f"{wf.name}::{job_name} must fail with fork error",
                    )
                guarded_jobs += 1

        self.assertGreaterEqual(guarded_jobs, 44)

    def test_publish_release_and_auto_pr_workflow_hygiene(self) -> None:
        pub_action = (ROOT / ".github" / "actions" / "publish-release" / "action.yml").read_text(encoding="utf-8")
        self.assertIn('"melt-seed", "telegram-channel-state"', pub_action)
        self.assertNotIn("failed for {chat_id}: {exc}", pub_action)

        for wf_name in ("add-device.yml", "add-manager.yml", "add-source.yml"):
            wf_text = (WORKFLOWS_DIR / wf_name).read_text(encoding="utf-8")
            self.assertIn('if [[ -n "${rel}" ]]; then', wf_text, wf_name)
            self.assertNotIn('[[ -n "${rel}" ]] && file_args+=(--file "${rel}")', wf_text, wf_name)
            if wf_name != "add-device.yml":
                self.assertIn("clean_key=", wf_text, wf_name)


if __name__ == "__main__":
    unittest.main()
