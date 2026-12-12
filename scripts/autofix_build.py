#!/usr/bin/env python3
"""Deterministic Kconfig dependency and compile/ccache auto-healer.

Subcommands:
  heal-kconfig      Inspect dropped required or extra_kconfig symbols after
                    ``make olddefconfig``, enable strictly whitelisted missing
                    Kconfig prerequisites via ``scripts/config``, and report.
  diagnose-compile  Analyze ``make-output.log`` after a failed kernel compile
                    and decide whether a single deterministic retry is safe:
                      - allowlisted Clang ``-Werror,-W...`` warnings ONLY when
                        no real non-warning compiler/linker error is present,
                      - corrupt ccache / ThinLTO bitcode cache, or
                      - compiler/linker OOM kill (``Killed`` / signal 9).
"""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import apply_extra_kconfig as aek  # noqa: E402

# Strictly non-arch, safe kernel prerequisites that olddefconfig may need enabled
# to keep user-requested features (KSU, SUSFS, NoMount, Droidspaces, BBR, MGLRU, ZRAM, WireGuard, etc.).
# Never include HAVE_*, ARCH_*, ARM64_*, sanitizers, or invasive debug options.
SAFE_PREREQ_WHITELIST: frozenset[str] = frozenset(
    {
        "KPROBES",
        "KRETPROBES",
        "KALLSYMS",
        "KALLSYMS_ALL",
        "OVERLAY_FS",
        "FS_POSIX_ACL",
        "TMPFS_POSIX_ACL",
        "TCP_CONG_ADVANCED",
        "NET_UDP_TUNNEL",
        "CRYPTO_ALGAPI",
        "ZRAM",
        "CRYPTO_ZSTD",
        "CRYPTO_LZ4",
        "NLS",
        "SYSVIPC",
        "POSIX_MQUEUE",
        "NAMESPACES",
        "IPC_NS",
        "PID_NS",
        "UTS_NS",
        "NET_NS",
        "USER_NS",
        "CGROUPS",
        "DEVTMPFS",
        "LRU_GEN",
        "KSU",
    }
)

# Curated prerequisite hints (supplemented by live Kconfig `depends on` parsing).
CURATED_PREREQS: dict[str, tuple[str, ...]] = {
    "KSU": ("KPROBES", "OVERLAY_FS"),
    "KSU_SUSFS": ("KSU", "OVERLAY_FS"),
    "NOMOUNT": ("OVERLAY_FS",),
    "LRU_GEN_ENABLED": ("LRU_GEN",),
    "TCP_CONG_BBR": ("TCP_CONG_ADVANCED",),
    "TCP_CONG_WESTWOOD": ("TCP_CONG_ADVANCED",),
    "ZRAM_DEF_COMP_ZSTD": ("ZRAM", "CRYPTO_ZSTD"),
    "ZRAM_DEF_COMP_LZ4": ("ZRAM", "CRYPTO_LZ4"),
    "WIREGUARD": ("NET_UDP_TUNNEL", "CRYPTO_ALGAPI"),
    "NTFS3_FS": ("NLS",),
    "IPC_NS": ("NAMESPACES",),
    "PID_NS": ("NAMESPACES",),
    "UTS_NS": ("NAMESPACES",),
    "NET_NS": ("NAMESPACES",),
    "USER_NS": ("NAMESPACES",),
}

# Only non-UB style/unused/deprecation Clang warnings that frequently break out-of-tree
# SUSFS/KSU/NoMount patches under newer Clang/LLVM toolchains.
# Real bug warnings (implicit-function-declaration, incompatible-pointer-types, int-conversion,
# uninitialized, return-type, array-bounds, format-security) are intentionally excluded.
SAFE_WNO_ERROR_FLAGS: frozenset[str] = frozenset(
    {
        "unused-function",
        "unused-variable",
        "unused-but-set-variable",
        "unused-const-variable",
        "unused-label",
        "unused-value",
        "deprecated-declarations",
        "deprecated-non-prototype",
        "strict-prototypes",
        "enum-conversion",
        "implicit-int-conversion",
        "shorten-64-to-32",
        "sign-compare",
        "tautological-compare",
        "tautological-constant-out-of-range-compare",
        "frame-larger-than",
        "missing-prototypes",
        "missing-declarations",
        "missing-field-initializers",
    }
)

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
WERROR_LINE_RE = re.compile(r"\berror:.*\[-Werror,(-W([a-zA-Z0-9_+-]+)(?:=[^\]]*)?)\]")
HARD_ERROR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bfatal\s+error:\s+", re.IGNORECASE),
    re.compile(r"\bld\.lld:\s+error:", re.IGNORECASE),
    re.compile(r"\bundefined (?:reference to|symbol:)", re.IGNORECASE),
    re.compile(r"\bmultiple definition of\b", re.IGNORECASE),
    re.compile(r"\bNo rule to make target\b"),
    re.compile(r"\berror:\s+", re.IGNORECASE),
)
CACHE_CORRUPT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Invalid bitcode signature", re.IGNORECASE),
    re.compile(r"Bitcode stream should be a multiple of 4 bytes", re.IGNORECASE),
    re.compile(r"(?:Corrupted|malformed)\s+bitcode", re.IGNORECASE),
    re.compile(r"ThinLTO.*(?:corrupt|invalid bitcode|version mismatch)", re.IGNORECASE),
    re.compile(r"\bccache:\s+error:", re.IGNORECASE),
    re.compile(r"file not recognized:\s+File format not recognized", re.IGNORECASE),
)
OOM_KILL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:clang(?:\+\+|-[0-9]+)?|ld\.lld).*(?:Killed|terminated with signal 9|Cannot allocate memory|out of memory)",
        re.IGNORECASE,
    ),
    re.compile(r"unable to execute command:\s*Killed\b", re.IGNORECASE),
)
KCONFIG_DEF_RE = re.compile(r"^\s*(?:menu)?config\s+([A-Z][A-Z0-9_]*)\s*$")
DEPENDS_ON_RE = re.compile(r"^\s*depends\s+on\s+(.+)$")
POSITIVE_SYM_RE = re.compile(r"(?<![!A-Za-z0-9_])([A-Z][A-Z0-9_]{1,63})(?![A-Za-z0-9_])")


def _strip_ansi(line: str) -> str:
    return ANSI_RE.sub("", line).rstrip()


def parse_kconfig_depends(kernel_dir: Path, symbols: set[str]) -> dict[str, list[str]]:
    """Find ``depends on`` expressions for ``symbols`` across Kconfig files in ``kernel_dir``."""
    found: dict[str, list[str]] = {}
    if not symbols or not kernel_dir.is_dir():
        return found
    for kpath in sorted(kernel_dir.rglob("Kconfig*")):
        if not kpath.is_file():
            continue
        # Skip build output directory to stay fast.
        if "out" in kpath.relative_to(kernel_dir).parts:
            continue
        try:
            lines = kpath.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        current_sym: str | None = None
        for raw in lines:
            m_def = KCONFIG_DEF_RE.match(raw)
            if m_def:
                sym = m_def.group(1)
                current_sym = sym if sym in symbols else None
                continue
            if current_sym is not None:
                if raw and not raw[0].isspace() and not raw.lstrip().startswith("#"):
                    current_sym = None
                    continue
                m_dep = DEPENDS_ON_RE.match(raw)
                if m_dep:
                    found.setdefault(current_sym, []).append(m_dep.group(1).strip())
    return found


def _extract_positive_deps(expr: str) -> list[str]:
    """Extract simple positive prerequisite symbols from a Kconfig ``depends on`` expression."""
    # Ignore OR branches (A || B) because choosing between alternatives is ambiguous.
    deps: list[str] = []
    for clause in expr.split("&&"):
        part = clause.strip()
        if not part or "||" in part or "!" in part or "=" in part or "(" in part or ")" in part:
            continue
        m = POSITIVE_SYM_RE.fullmatch(part)
        if m:
            deps.append(m.group(1))
    return deps


def _normalize_req_spec(raw: str) -> tuple[str, set[str]]:
    sym_raw, _, val_raw = raw.partition("=")
    sym = sym_raw.strip()
    if sym.startswith("CONFIG_"):
        sym = sym[7:]
    vals = {v.strip() for v in val_raw.split("|") if v.strip()} or {"y"}
    return sym, vals


def heal_kconfig(
    *,
    kernel_dir: Path,
    config_file: Path,
    required_specs: list[str],
    extra_kconfig: str = "",
    report_out: Path | None = None,
) -> dict[str, Any]:
    """Detect dropped Kconfig symbols and enable safe missing prerequisites via ``scripts/config``."""
    parsed = aek.parse_kconfig_file(config_file)
    dropped: list[tuple[str, str]] = []  # (sym, desired_enable_val)
    seen_dropped: set[str] = set()

    for spec in required_specs:
        if not spec.strip():
            continue
        sym, allowed = _normalize_req_spec(spec)
        actual = parsed.get(sym, "not set")
        if actual not in allowed and sym not in seen_dropped:
            seen_dropped.add(sym)
            dropped.append((sym, "y" if "y" in allowed else sorted(allowed)[0]))

    if extra_kconfig.strip():
        ver = aek.verify_extra_kconfig(config_file, extra_kconfig)
        for sym, wanted, _actual in ver["dropped"]:
            if wanted in {"y", "m"} and sym not in seen_dropped:
                seen_dropped.add(sym)
                dropped.append((sym, wanted))

    if not dropped:
        return {"healed": False, "dropped": [], "enabled_prereqs": [], "diagnostics": []}

    dropped_syms = {sym for sym, _ in dropped}
    kconfig_deps = parse_kconfig_depends(kernel_dir, dropped_syms)

    prereqs_to_enable: list[str] = []
    seen_prereqs: set[str] = set()
    diagnostics: list[str] = []

    for sym, _val in dropped:
        candidate_deps: list[str] = list(CURATED_PREREQS.get(sym, ()))
        dep_exprs = kconfig_deps.get(sym, [])
        for expr in dep_exprs:
            candidate_deps.extend(_extract_positive_deps(expr))

        added_for_sym: list[str] = []
        for dep in candidate_deps:
            if dep in SAFE_PREREQ_WHITELIST and parsed.get(dep, "not set") not in {"y", "m"}:
                if dep not in seen_prereqs:
                    seen_prereqs.add(dep)
                    prereqs_to_enable.append(dep)
                added_for_sym.append(dep)

        if not added_for_sym and dep_exprs:
            diagnostics.append(f"CONFIG_{sym} depends on: {' && '.join(dep_exprs)}")

    if not prereqs_to_enable:
        for diag in diagnostics:
            print(f"::warning::Kconfig dependency hint: {diag}", file=sys.stderr)
        return {
            "healed": False,
            "dropped": [s for s, _ in dropped],
            "enabled_prereqs": [],
            "diagnostics": diagnostics,
        }

    scripts_config = kernel_dir / "scripts" / "config"
    if not scripts_config.is_file():
        return {
            "healed": False,
            "dropped": [s for s, _ in dropped],
            "enabled_prereqs": [],
            "diagnostics": [f"Missing {scripts_config}"],
        }

    cfg_args: list[str] = []
    for dep in prereqs_to_enable:
        cfg_args.extend(["-e", dep])
    for sym, desired in dropped:
        cfg_args.extend(["-m" if desired == "m" else "-e", sym])

    proc = subprocess.run(
        [str(scripts_config), "--file", str(config_file), *cfg_args],
        cwd=str(kernel_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return {
            "healed": False,
            "dropped": [s for s, _ in dropped],
            "enabled_prereqs": [],
            "diagnostics": [(proc.stderr or proc.stdout).strip()],
        }

    prereq_label = ", ".join(f"CONFIG_{d}=y" for d in prereqs_to_enable[:6])
    drop_label = ", ".join(f"CONFIG_{s}" for s, _ in dropped[:6])
    msg = f"Kconfig auto-heal: enabled {prereq_label} for dropped {drop_label}"
    print(msg)
    if report_out is not None:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        with report_out.open("a", encoding="utf-8") as fh:
            fh.write(msg + "\n")

    return {
        "healed": True,
        "dropped": [s for s, _ in dropped],
        "enabled_prereqs": prereqs_to_enable,
        "diagnostics": diagnostics,
    }


def diagnose_compile_log(log_text: str, *, current_jobs: int = 4) -> dict[str, Any]:
    """Classify a failed kernel compile log into a safe single-shot retry plan."""
    lines = [_strip_ansi(raw) for raw in (log_text or "").splitlines()]
    # Inspect the tail cluster (up to last 400 lines) where the fatal compile failure lives.
    tail = lines[-400:]

    clear_cache = any(pat.search(ln) for ln in tail for pat in CACHE_CORRUPT_PATTERNS)
    reduce_jobs = any(pat.search(ln) for ln in tail for pat in OOM_KILL_PATTERNS)

    safe_wflags: list[str] = []
    seen_wflags: set[str] = set()
    has_non_allowlisted_error = False

    for ln in tail:
        m_werr = WERROR_LINE_RE.search(ln)
        if m_werr:
            base_flag = m_werr.group(2)
            if base_flag in SAFE_WNO_ERROR_FLAGS:
                if base_flag not in seen_wflags:
                    seen_wflags.add(base_flag)
                    safe_wflags.append(base_flag)
            else:
                has_non_allowlisted_error = True
            continue
        if any(pat.search(ln) for pat in HARD_ERROR_PATTERNS):
            has_non_allowlisted_error = True

    kcflags_parts: list[str] = []
    if safe_wflags and not has_non_allowlisted_error:
        kcflags_parts = [f"-Wno-error={flag}" for flag in safe_wflags]

    retry_jobs = max(1, int(current_jobs or 1) // 2) if reduce_jobs else max(1, int(current_jobs or 1))
    reasons: list[str] = []
    if clear_cache:
        reasons.append("cleared corrupt ccache/ThinLTO bitcode cache")
    if reduce_jobs:
        reasons.append(f"reduced parallel jobs {current_jobs} -> {retry_jobs} after OOM kill")
    if kcflags_parts:
        reasons.append(f"added {' '.join(kcflags_parts)} for safe Clang -Werror warnings")

    should_retry = bool(reasons)
    return {
        "should_retry": should_retry,
        "kcflags": " ".join(kcflags_parts),
        "clear_cache": clear_cache,
        "reduce_jobs": reduce_jobs,
        "retry_jobs": retry_jobs,
        "reason": "; ".join(reasons),
    }


def _write_shell_env(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{k}={shlex.quote(v)}" for k, v in values.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_kc = sub.add_parser("heal-kconfig", help="Heal safe missing Kconfig prerequisites")
    p_kc.add_argument("--kernel-dir", type=Path, required=True)
    p_kc.add_argument("--config-file", type=Path, required=True)
    p_kc.add_argument("--require", action="append", default=[], help="Required SYMBOL=val (repeatable)")
    p_kc.add_argument("--extra-kconfig", default="", help="Optional extra_kconfig spec")
    p_kc.add_argument("--env-out", type=Path, default=None)
    p_kc.add_argument("--report-out", type=Path, default=None)

    p_cc = sub.add_parser("diagnose-compile", help="Diagnose failed compile log for safe 1x retry")
    p_cc.add_argument("--log", type=Path, required=True)
    p_cc.add_argument("--current-jobs", type=int, default=4)
    p_cc.add_argument("--env-out", type=Path, default=None)
    p_cc.add_argument("--report-out", type=Path, default=None)

    args = parser.parse_args(argv)

    if args.cmd == "heal-kconfig":
        res = heal_kconfig(
            kernel_dir=args.kernel_dir.resolve(),
            config_file=args.config_file.resolve(),
            required_specs=args.require,
            extra_kconfig=args.extra_kconfig,
            report_out=args.report_out,
        )
        if args.env_out is not None:
            _write_shell_env(
                args.env_out,
                {
                    "KCONFIG_HEALED": "true" if res["healed"] else "false",
                    "KCONFIG_HEALED_PREREQS": " ".join(res["enabled_prereqs"]),
                },
            )
        return 0

    if args.cmd == "diagnose-compile":
        log_text = args.log.read_text(encoding="utf-8", errors="replace") if args.log.is_file() else ""
        res = diagnose_compile_log(log_text, current_jobs=max(1, args.current_jobs))
        if res["should_retry"]:
            msg = f"Compile auto-heal (1x retry): {res['reason']}"
            print(msg)
            if args.report_out is not None:
                args.report_out.parent.mkdir(parents=True, exist_ok=True)
                with args.report_out.open("a", encoding="utf-8") as fh:
                    fh.write(msg + "\n")
        if args.env_out is not None:
            _write_shell_env(
                args.env_out,
                {
                    "AUTOFIX_SHOULD_RETRY": "true" if res["should_retry"] else "false",
                    "AUTOFIX_KCFLAGS": str(res["kcflags"]),
                    "AUTOFIX_CLEAR_CACHE": "true" if res["clear_cache"] else "false",
                    "AUTOFIX_REDUCE_JOBS": "true" if res["reduce_jobs"] else "false",
                    "AUTOFIX_RETRY_JOBS": str(res["retry_jobs"]),
                    "AUTOFIX_REASON": str(res["reason"]),
                },
            )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
