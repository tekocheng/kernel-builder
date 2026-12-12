#!/usr/bin/env python3
"""Fast zero-compile SUSFS & KernelSU patch sandbox and ROM x Manager compatibility matrix.

Uses blobless sparse checkouts of only the files touched by SUSFS patches so a single
``/testsusfs`` sandbox check finishes in ~60 seconds and a full ROM x Manager matrix
finishes in ~2 minutes without downloading full kernel histories or toolchains.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import check_patch_conflicts as cpc  # noqa: E402
import gh_http  # noqa: E402
import proof_susfs_pr as psp  # noqa: E402
import susfs_autofix as sa  # noqa: E402

DEFAULT_MATRIX_SOURCES: tuple[str, ...] = (
    "aospa-shadedark",
    "lineage",
    "evolutionx",
    "pixelos",
    "bouquet",
    "melt",
)


def _branch_for_source(source_key: str, sources_cfg: dict[str, Any]) -> str:
    if source_key in sources_cfg:
        return str(sources_cfg[source_key].get("susfs_branch") or "gki-android12-5.10").strip()
    return "gki-android12-5.10"


def _resolve_susfs_ref(
    patch_cfg: dict[str, Any],
    *,
    branch: str,
    channel: str,
    susfs_ref_override: str,
) -> tuple[str, str, str]:
    susfs = patch_cfg["susfs"]
    repo_url = str(susfs["repo"])
    ch = (susfs.get("channels") or {}).get(channel) or {}
    ch_ref = str((ch.get("refs") or {}).get(branch) or ch.get("ref") or "").strip()
    ch_ksu = str((ch.get("ksu_refs") or {}).get(branch) or ch.get("ksu_ref") or "").strip()
    return repo_url, (susfs_ref_override.strip() or ch_ref), ch_ksu


def run_sandbox(
    *,
    source_key: str,
    manager_key: str,
    susfs_channel: str = "latest",
    susfs_ref_override: str = "",
    ksu_ref_override: str = "",
    sources_path: Path = ROOT / "config" / "sources.json",
    managers_path: Path = ROOT / "config" / "managers.json",
    patch_config_path: Path = ROOT / "config" / "patch.json",
) -> dict[str, Any]:
    sources_cfg = json.loads(sources_path.read_text(encoding="utf-8"))
    managers_cfg = json.loads(managers_path.read_text(encoding="utf-8"))
    patch_cfg = json.loads(patch_config_path.read_text(encoding="utf-8"))

    if source_key not in sources_cfg and source_key not in cpc.PZQQT_TARGETS:
        raise ValueError(f"Unknown source '{source_key}'")
    if manager_key not in managers_cfg or manager_key == "none":
        raise ValueError(f"Unknown or unsupported manager '{manager_key}'")

    branch = _branch_for_source(source_key, sources_cfg)
    repo_url, susfs_ref, ch_ksu_ref = _resolve_susfs_ref(
        patch_cfg,
        branch=branch,
        channel=susfs_channel,
        susfs_ref_override=susfs_ref_override,
    )
    mgr_entry = managers_cfg[manager_key]
    mgr_repo = str(mgr_entry.get("repo") or "")
    mgr_ref = (
        ksu_ref_override.strip()
        or (ch_ksu_ref if manager_key == "kernelsu" and ch_ksu_ref else "")
        or str(mgr_entry.get("susfs_ref") or mgr_entry.get("ref") or "main")
    )

    with tempfile.TemporaryDirectory(prefix="susfs-sandbox-") as td:
        tmp = Path(td)
        susfs_dir = tmp / "susfs4ksu"
        ok_s, susfs_sha, s_err = psp._clone_susfs_commit(repo_url, branch, susfs_ref, susfs_dir)
        if not ok_s:
            return {
                "ok": False,
                "source": source_key,
                "manager": manager_key,
                "branch": branch,
                "channel": susfs_channel,
                "susfs_sha": susfs_ref[:12] or "tip",
                "kernel_result": {"status": "ERROR", "detail": s_err[:140]},
                "manager_result": {"status": "ERROR", "detail": "skipped (susfs clone failed)"},
            }

        suffix = branch[len("gki-") :] if branch.startswith("gki-") else branch
        kpatch = susfs_dir / "kernel_patches" / f"50_add_susfs_in_gki-{suffix}.patch"
        hpatch = susfs_dir / "kernel_patches" / "KernelSU" / "10_enable_susfs_for_ksu.patch"

        k_res = (
            psp.proof_target_tree(
                source_key=source_key,
                sources_cfg=sources_cfg,
                kernel_patch=kpatch,
                work_dir=tmp,
                strict_git_apply=(source_key in cpc.PZQQT_TARGETS),
            )
            if kpatch.is_file()
            else {"target": source_key, "kind": "kernel", "ref": branch, "status": "ERROR", "detail": f"missing {kpatch.name}"}
        )

        m_res = (
            psp.proof_official_ksu(
                ksu_repo=mgr_repo,
                ksu_ref=mgr_ref,
                hook_patch=hpatch,
                work_dir=tmp,
                strict_git_apply=True,
            )
            if hpatch.is_file()
            else {"target": mgr_repo, "kind": "manager", "ref": mgr_ref, "status": "ERROR", "detail": "missing 10_enable_susfs_for_ksu.patch"}
        )

        # If official KernelSU @ main conflicted on susfs=latest, also test auto-sync discovery!
        if (
            m_res["status"] == "CONFLICT"
            and manager_key == "kernelsu"
            and not ksu_ref_override.strip()
        ):
            cands = sa.discover_synced_ksu_commits(susfs_dir, "HEAD", stable_ksu_ref=ch_ksu_ref)
            for cand_ksu in cands[:2]:
                if cand_ksu == mgr_ref:
                    continue
                retry_res = psp.proof_official_ksu(
                    ksu_repo=mgr_repo,
                    ksu_ref=cand_ksu,
                    hook_patch=hpatch,
                    work_dir=tmp,
                    strict_git_apply=True,
                )
                if retry_res["status"] in {"CLEAN", "ADAPTED"}:
                    m_res = {
                        **retry_res,
                        "status": "AUTO-SYNCED",
                        "detail": f"main conflicted; auto-sync to {cand_ksu[:12]} passes ({retry_res['status'].lower()})",
                    }
                    break

        ok = k_res["status"] in {"CLEAN", "ADAPTED", "BUILTIN"} and m_res["status"] in {
            "CLEAN",
            "ADAPTED",
            "BUILTIN",
            "AUTO-SYNCED",
        }
        return {
            "ok": ok,
            "source": source_key,
            "manager": manager_key,
            "branch": branch,
            "channel": susfs_channel,
            "susfs_sha": susfs_sha[:12],
            "kernel_result": k_res,
            "manager_result": m_res,
        }


def run_matrix(
    *,
    channels: list[str],
    sources: list[str] | None = None,
    managers: list[str] | None = None,
    sources_path: Path = ROOT / "config" / "sources.json",
    managers_path: Path = ROOT / "config" / "managers.json",
    patch_config_path: Path = ROOT / "config" / "patch.json",
    max_workers: int = 4,
) -> dict[str, Any]:
    """Run a fast deduplicated ROM + Manager compatibility matrix per SUSFS channel."""
    sources_cfg = json.loads(sources_path.read_text(encoding="utf-8"))
    managers_cfg = json.loads(managers_path.read_text(encoding="utf-8"))
    patch_cfg = json.loads(patch_config_path.read_text(encoding="utf-8"))

    target_sources = [s for s in (sources or list(DEFAULT_MATRIX_SOURCES)) if s in sources_cfg or s in cpc.PZQQT_TARGETS]
    target_managers = [m for m in (managers or [k for k in managers_cfg if k != "none"]) if m in managers_cfg and m != "none"]

    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="susfs-matrix-") as td:
        tmp = Path(td)
        for ch in channels:
            branches_needed = sorted({_branch_for_source(s, sources_cfg) for s in target_sources})
            susfs_dirs: dict[str, tuple[Path, str, str]] = {}
            for br in branches_needed:
                repo_url, susfs_ref, ch_ksu = _resolve_susfs_ref(
                    patch_cfg, branch=br, channel=ch, susfs_ref_override=""
                )
                sdir = tmp / f"susfs-{ch}-{br}"
                ok_s, sha, _ = psp._clone_susfs_commit(repo_url, br, susfs_ref, sdir)
                if ok_s:
                    susfs_dirs[br] = (sdir, sha[:12], ch_ksu)

            kernel_rows: dict[str, dict[str, str]] = {}
            manager_rows: dict[tuple[str, str], dict[str, str]] = {}

            work_dir = tmp / f"work-{ch}"
            work_dir.mkdir(parents=True, exist_ok=True)
            with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
                k_futs = {}
                for src in target_sources:
                    br = _branch_for_source(src, sources_cfg)
                    if br not in susfs_dirs:
                        kernel_rows[src] = {"target": src, "status": "ERROR", "detail": f"susfs {br} clone failed"}
                        continue
                    sdir, _, _ = susfs_dirs[br]
                    suffix = br[len("gki-") :] if br.startswith("gki-") else br
                    kpatch = sdir / "kernel_patches" / f"50_add_susfs_in_gki-{suffix}.patch"
                    k_futs[
                        pool.submit(
                            psp.proof_target_tree,
                            source_key=src,
                            sources_cfg=sources_cfg,
                            kernel_patch=kpatch,
                            work_dir=work_dir,
                            strict_git_apply=(src in cpc.PZQQT_TARGETS),
                        )
                    ] = src

                m_futs = {}
                for br, (sdir, _, ch_ksu) in susfs_dirs.items():
                    hpatch = sdir / "kernel_patches" / "KernelSU" / "10_enable_susfs_for_ksu.patch"
                    for mgr in target_managers:
                        me = managers_cfg[mgr]
                        m_ref = (ch_ksu if mgr == "kernelsu" and ch_ksu else "") or str(me.get("susfs_ref") or me.get("ref") or "main")
                        m_futs[
                            pool.submit(
                                psp.proof_official_ksu,
                                ksu_repo=str(me["repo"]),
                                ksu_ref=m_ref,
                                hook_patch=hpatch,
                                work_dir=work_dir,
                                strict_git_apply=True,
                            )
                        ] = (br, mgr)

                for fut in as_completed(k_futs):
                    kernel_rows[k_futs[fut]] = fut.result()
                for fut in as_completed(m_futs):
                    manager_rows[m_futs[fut]] = fut.result()

            results.append(
                {
                    "channel": ch,
                    "susfs_commits": {br: info[1] for br, info in susfs_dirs.items()},
                    "kernel_rows": [kernel_rows[s] for s in target_sources if s in kernel_rows],
                    "manager_rows": [
                        {"branch": br, "manager": mgr, **manager_rows[(br, mgr)]}
                        for br in branches_needed
                        for mgr in target_managers
                        if (br, mgr) in manager_rows
                    ],
                }
            )
            shutil.rmtree(work_dir, ignore_errors=True)

    return {"channels": results}


def _md_cell(value: Any) -> str:
    return str(value or "").replace("|", "\\|")


def render_sandbox_markdown(rep: dict[str, Any]) -> str:
    verdict = "PASS" if rep["ok"] else "CONFLICT"
    k = rep["kernel_result"]
    m = rep["manager_result"]
    lines = [
        f"### SUSFS Sandbox Test ({verdict})",
        "",
        f"- Source: `{rep['source']}` · Manager: `{rep['manager']}` · Branch: `{rep['branch']}` · Channel: `{rep['channel']}` (`{rep['susfs_sha']}`)",
        "",
        "| Component | Status | Detail |",
        "| --- | --- | --- |",
        f"| Kernel patch | **{k['status']}** | {_md_cell(k.get('detail', ''))} |",
        f"| Manager hook | **{m['status']}** | {_md_cell(m.get('detail', ''))} |",
        "",
    ]
    return "\n".join(lines)


def render_matrix_markdown(data: dict[str, Any]) -> str:
    lines = ["## SUSFS Compatibility Matrix", ""]
    for ch_rep in data["channels"]:
        ch = ch_rep["channel"]
        pins = ", ".join(f"`{br}={sha}`" for br, sha in sorted(ch_rep["susfs_commits"].items()))
        lines.extend([f"### Channel: `{ch}` ({pins or 'n/a'})", ""])
        lines.extend(["| ROM Source | Status | Detail |", "| --- | --- | --- |"])
        for row in ch_rep["kernel_rows"]:
            lines.append(f"| `{row['target']}` | **{row['status']}** | {_md_cell(row.get('detail', ''))} |")
        lines.extend(["", "| Branch | Manager | Status | Detail |", "| --- | --- | --- | --- |"])
        for row in ch_rep["manager_rows"]:
            lines.append(
                f"| `{row['branch']}` | `{row['manager']}` | **{row['status']}** | {_md_cell(row.get('detail', ''))} |"
            )
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sb = sub.add_parser("sandbox", help="Test one ROM + manager + SUSFS ref combo")
    p_sb.add_argument("--source", required=True)
    p_sb.add_argument("--manager", default="kernelsu")
    p_sb.add_argument("--susfs", default="latest")
    p_sb.add_argument("--susfs-ref", default="")
    p_sb.add_argument("--ksu-ref", default="")
    p_sb.add_argument("--step-summary", type=Path, default=None)
    p_sb.add_argument("--send-telegram", action="store_true")
    p_sb.add_argument("--run-url", default="")

    p_mx = sub.add_parser("matrix", help="Run full ROM x Manager compatibility matrix")
    p_mx.add_argument("--channel", default="both", choices=["stable", "latest", "both"])
    p_mx.add_argument("--jobs", type=int, default=4)
    p_mx.add_argument("--step-summary", type=Path, default=None)
    p_mx.add_argument("--send-telegram", action="store_true")
    p_mx.add_argument("--run-url", default="")

    args = parser.parse_args(argv)

    if args.cmd == "sandbox":
        rep = run_sandbox(
            source_key=args.source.strip(),
            manager_key=args.manager.strip(),
            susfs_channel=args.susfs.strip(),
            susfs_ref_override=args.susfs_ref.strip(),
            ksu_ref_override=args.ksu_ref.strip(),
        )
        md = render_sandbox_markdown(rep)
        print(md)
        if args.step_summary:
            with args.step_summary.open("a", encoding="utf-8") as fh:
                fh.write(md)
        if args.send_telegram:
            verdict = "PASS" if rep["ok"] else "CONFLICT"
            msg = (
                f"SUSFS Sandbox [{verdict}]\n"
                f"Source: {rep['source']} | Manager: {rep['manager']}\n"
                f"SUSFS: {rep['branch']} ({rep['channel']} @ {rep['susfs_sha']})\n"
                f"Kernel: {rep['kernel_result']['status']} - {rep['kernel_result'].get('detail', '')}\n"
                f"Manager: {rep['manager_result']['status']} - {rep['manager_result'].get('detail', '')}"
            )
            if args.run_url:
                msg += f"\n{args.run_url}"
            gh_http.send_telegram_text(
                os.environ.get("TELEGRAM_BOT_TOKEN", ""),
                os.environ.get("TELEGRAM_CHAT_ID", ""),
                msg,
                label="Telegram SUSFS sandbox notification",
            )
        return 0 if rep["ok"] else 1

    channels = ["stable", "latest"] if args.channel == "both" else [args.channel]
    data = run_matrix(channels=channels, max_workers=max(1, args.jobs))
    md = render_matrix_markdown(data)
    print(md)
    if args.step_summary:
        with args.step_summary.open("a", encoding="utf-8") as fh:
            fh.write(md)
    if args.send_telegram:
        tg_lines = ["SUSFS Compatibility Matrix"]
        for ch_rep in data["channels"]:
            k_bad = [r["target"] for r in ch_rep["kernel_rows"] if r["status"] in {"CONFLICT", "ERROR"}]
            m_bad = [f"{r['branch']}/{r['manager']}" for r in ch_rep["manager_rows"] if r["status"] in {"CONFLICT", "ERROR"}]
            k_ok = len(ch_rep["kernel_rows"]) - len(k_bad)
            m_ok = len(ch_rep["manager_rows"]) - len(m_bad)
            tg_lines.append(f"- {ch_rep['channel']}: kernels {k_ok}/{len(ch_rep['kernel_rows'])}, managers {m_ok}/{len(ch_rep['manager_rows'])}")
            if k_bad:
                tg_lines.append(f"  kernel conflicts: {', '.join(k_bad)}")
            if m_bad:
                tg_lines.append(f"  manager conflicts: {', '.join(m_bad)}")
        if args.run_url:
            tg_lines.append(args.run_url)
        gh_http.send_telegram_text(
            os.environ.get("TELEGRAM_BOT_TOKEN", ""),
            os.environ.get("TELEGRAM_CHAT_ID", ""),
            "\n".join(tg_lines),
            label="Telegram SUSFS matrix notification",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
