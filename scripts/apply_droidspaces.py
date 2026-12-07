#!/usr/bin/env python3
"""Apply Droidspaces GKI kABI patches and ABI-safe kernel config options.

Based on the official Droidspaces kernel configuration guide:
https://github.com/ravindu644/Droidspaces-OSS/blob/main/Documentation/Kernel-Configuration.md

On GKI kernels (5.4+), enabling CONFIG_SYSVIPC, CONFIG_IPC_NS, and
CONFIG_POSIX_MQUEUE shifts struct layouts and breaks the GKI kABI unless
those fields are relocated into reserved ANDROID_KABI padding slots.
This script performs the exact kABI padding relocation cleanly across
GKI 5.4..6.6 and 6.12+ trees without brittle unified-diff context offsets,
and enables the official ABI-safe GKI options (intentionally leaving
CONFIG_CFS_BANDWIDTH and CONFIG_CGROUP_PIDS untouched).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

# Official GKI ABI-safe Droidspaces options (Step 2 of Kernel-Configuration.md).
CORE_CONFIGS = (
    "SYSVIPC",
    "POSIX_MQUEUE",
    "IPC_NS",
    "PID_NS",
    "DEVTMPFS",
    "NETFILTER_XT_MATCH_ADDRTYPE",
)

RECOMMENDED_CONFIGS = (
    "USER_NS",
    "IP6_NF_NAT",
    "IP6_NF_TARGET_MASQUERADE",
    "MACVLAN",
    "IP_NF_TARGET_REJECT",
    "IP6_NF_TARGET_REJECT",
    "NETFILTER_XT_TARGET_LOG",
    "NETFILTER_XT_MATCH_RECENT",
    "IP_SET",
    "IP_SET_HASH_IP",
    "IP_SET_HASH_NET",
    "NETFILTER_XT_SET",
    "TMPFS_POSIX_ACL",
    "TMPFS_XATTR",
)

ALL_GKI_CONFIGS = CORE_CONFIGS + RECOMMENDED_CONFIGS


def read_kernel_version(kernel_dir: Path) -> tuple[int, int]:
    makefile = kernel_dir / "Makefile"
    if not makefile.is_file():
        raise RuntimeError(f"Missing Makefile in {kernel_dir}")
    text = makefile.read_text(encoding="utf-8", errors="replace")
    m_ver = re.search(r"(?m)^VERSION\s*=\s*(\d+)", text)
    m_pat = re.search(r"(?m)^PATCHLEVEL\s*=\s*(\d+)", text)
    if not m_ver or not m_pat:
        raise RuntimeError(f"Could not parse VERSION/PATCHLEVEL from {makefile}")
    return int(m_ver.group(1)), int(m_pat.group(1))


def find_struct_span(text: str, struct_name: str) -> tuple[int, int]:
    start_m = re.search(rf"(?m)^struct\s+{re.escape(struct_name)}\s*\{{", text)
    if not start_m:
        raise RuntimeError(f"Could not locate 'struct {struct_name} {{'")
    end_m = re.search(r"(?m)^\};", text[start_m.end():])
    if not end_m:
        raise RuntimeError(f"Could not locate end of 'struct {struct_name}'")
    return start_m.start(), start_m.end() + end_m.end()


def patch_sysvipc_below_612(sched_path: Path) -> str:
    text = sched_path.read_text(encoding="utf-8")
    if re.search(r"ANDROID_KABI_USE\(\s*\d+\s*,\s*struct\s+sysv_sem\s+sysvsem\s*\)", text):
        return "kabi-existing"

    s_start, s_end = find_struct_span(text, "task_struct")
    body = text[s_start:s_end]

    # 1. Comment out the original SYSVIPC fields inside struct task_struct
    sysv_pat = re.compile(
        r"(?m)(#ifdef\s+CONFIG_SYSVIPC\n)"
        r"([ \t]+)struct\s+sysv_sem\s+sysvsem;\n"
        r"([ \t]+)struct\s+sysv_shm\s+sysvshm;\n"
        r"(#endif)"
    )
    m_sysv = sysv_pat.search(body)
    if not m_sysv:
        raise RuntimeError("Could not find uncommented sysvsem/sysvshm block in struct task_struct")
    body = (
        body[:m_sysv.start()]
        + f"{m_sysv.group(1)}{m_sysv.group(2)}// struct sysv_sem\t\t\tsysvsem;\n"
        + f"{m_sysv.group(3)}// struct sysv_shm\t\t\tsysvshm;\n"
        + m_sysv.group(4)
        + body[m_sysv.end():]
    )

    # 2. Relocate into reserved ANDROID_KABI slots: prefer 6_7_8, then 3_4_5, then 1_2_3
    chosen = None
    for slots in ((6, 7, 8), (3, 4, 5), (1, 2, 3)):
        a, b, c = slots
        res_pat = re.compile(
            rf"(?m)^([ \t]+)ANDROID_KABI_RESERVE\({a}\);\n"
            rf"([ \t]+)ANDROID_KABI_RESERVE\({b}\);\n"
            rf"([ \t]+)ANDROID_KABI_RESERVE\({c}\);"
        )
        m_res = res_pat.search(body)
        if m_res:
            ind = m_res.group(1)
            replacement = (
                "#ifdef CONFIG_SYSVIPC\n"
                f"{ind}ANDROID_KABI_USE({a}, struct sysv_sem sysvsem);\n"
                f"{ind}_ANDROID_KABI_REPLACE(ANDROID_KABI_RESERVE({b}); ANDROID_KABI_RESERVE({c}), struct sysv_shm sysvshm);\n"
                "#else\n"
                f"{ind}ANDROID_KABI_RESERVE({a});\n"
                f"{ind}ANDROID_KABI_RESERVE({b});\n"
                f"{ind}ANDROID_KABI_RESERVE({c});\n"
                "#endif"
            )
            body = body[:m_res.start()] + replacement + body[m_res.end():]
            chosen = f"kabi-{a}_{b}_{c}"
            break

    if not chosen:
        raise RuntimeError("No free triple of ANDROID_KABI_RESERVE slots (6-8, 3-5, or 1-3) in struct task_struct")

    sched_path.write_text(text[:s_start] + body + text[s_end:], encoding="utf-8")
    return chosen


def patch_sysvipc_612_plus(sched_path: Path) -> str:
    text = sched_path.read_text(encoding="utf-8")
    if "__kabi_ignored_0" in text and "struct sysv_sem" in text:
        return "kabi-6.12-existing"

    s_start, s_end = find_struct_span(text, "task_struct")
    body = text[s_start:s_end]

    sysv_pat = re.compile(
        r"(?m)(#ifdef\s+CONFIG_SYSVIPC\n)"
        r"([ \t]+)struct\s+sysv_sem\s+sysvsem;\n"
        r"([ \t]+)struct\s+sysv_shm\s+sysvshm;\n"
        r"(#endif)"
    )
    m_sysv = sysv_pat.search(body)
    if not m_sysv:
        raise RuntimeError("Could not find uncommented sysvsem/sysvshm block in struct task_struct (6.12+)")
    body = (
        body[:m_sysv.start()]
        + f"{m_sysv.group(1)}{m_sysv.group(2)}// struct sysv_sem\t\t\tsysvsem;\n"
        + f"{m_sysv.group(3)}// struct sysv_shm\t\t\tsysvshm;\n"
        + m_sysv.group(4)
        + body[m_sysv.end():]
    )

    rt_pat = re.compile(r"(?m)^([ \t]+unsigned\s+int\s+rt_priority;\n)")
    m_rt = rt_pat.search(body)
    if not m_rt:
        raise RuntimeError("Could not find rt_priority anchor in struct task_struct (6.12+)")
    insertion = (
        "\n"
        "#ifdef CONFIG_SYSVIPC\n"
        "\tunion {\n"
        "\t\tchar __kabi_ignored_0;\n"
        "\t\tstruct sysv_sem\t\t\tsysvsem;\n"
        "\t} __attribute__((packed));\n"
        "\tunion {\n"
        "\t\tchar __kabi_ignored_1;\n"
        "\t\tstruct sysv_shm\t\t\tsysvshm;\n"
        "\t} __attribute__((packed));\n"
        "#endif\n"
    )
    body = body[:m_rt.end()] + insertion + body[m_rt.end():]
    sched_path.write_text(text[:s_start] + body + text[s_end:], encoding="utf-8")
    return "kabi-6.12+"


def patch_posix_mqueue_510(user_path: Path) -> str:
    if not user_path.is_file():
        return ""
    text = user_path.read_text(encoding="utf-8")
    if re.search(r"ANDROID_KABI_USE\(\s*\d+\s*,\s*unsigned\s+long\s+mq_bytes\s*\)", text):
        return "mq-existing"

    s_start, s_end = find_struct_span(text, "user_struct")
    body = text[s_start:s_end]

    mq_pat = re.compile(
        r"(?m)(#ifdef\s+CONFIG_POSIX_MQUEUE\n(?:[ \t]*/\*.*\*/\n)?)"
        r"([ \t]+)(unsigned\s+long\s+mq_bytes;[^\n]*\n)"
        r"(#endif)"
    )
    m_mq = mq_pat.search(body)
    if not m_mq:
        # Kernel >= 5.14 moved mq_bytes out of struct user_struct; nothing to patch.
        return ""

    body = (
        body[:m_mq.start()]
        + f"{m_mq.group(1)}{m_mq.group(2)}//{m_mq.group(3)}{m_mq.group(4)}"
        + body[m_mq.end():]
    )

    chosen = None
    for slot in (1, 2):
        res_pat = re.compile(rf"(?m)^([ \t]+)ANDROID_KABI_RESERVE\({slot}\);")
        m_res = res_pat.search(body)
        if m_res:
            ind = m_res.group(1)
            replacement = (
                "#if defined(CONFIG_POSIX_MQUEUE)\n"
                f"{ind}ANDROID_KABI_USE({slot}, unsigned long mq_bytes);\n"
                "#else\n"
                f"{ind}ANDROID_KABI_RESERVE({slot});\n"
                "#endif"
            )
            body = body[:m_res.start()] + replacement + body[m_res.end():]
            chosen = f"mq-{slot}"
            break

    if not chosen:
        raise RuntimeError("No free ANDROID_KABI_RESERVE(1|2) slot in struct user_struct")

    user_path.write_text(text[:s_start] + body + text[s_end:], encoding="utf-8")
    return chosen


def apply_kabi_patches(kernel_dir: Path) -> str:
    major, minor = read_kernel_version(kernel_dir)
    sched_path = kernel_dir / "include" / "linux" / "sched.h"
    user_path = kernel_dir / "include" / "linux" / "sched" / "user.h"

    if (major, minor) < (5, 4):
        return f"non-gki-{major}.{minor}"

    tags: list[str] = []
    if (major, minor) >= (6, 12):
        tags.append(patch_sysvipc_612_plus(sched_path))
    else:
        tags.append(patch_sysvipc_below_612(sched_path))
        if (major, minor) <= (5, 10):
            mq_tag = patch_posix_mqueue_510(user_path)
            if mq_tag:
                tags.append(mq_tag)
    return "+".join(tags)


def apply_kconfig(kernel_dir: Path, config_file: Path) -> None:
    cfg_tool = kernel_dir / "scripts" / "config"
    if not cfg_tool.is_file():
        raise RuntimeError(f"Missing scripts/config in {kernel_dir}")
    cmd = [str(cfg_tool), "--file", str(config_file)]
    for opt in ALL_GKI_CONFIGS:
        cmd.extend(["-e", opt])
    subprocess.run(cmd, cwd=kernel_dir, check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply Droidspaces GKI kABI patches and kernel configs.")
    parser.add_argument("--kernel-dir", required=True, help="Path to kernel source tree")
    parser.add_argument("--config-file", default="", help="Optional .config path; when set, enables ABI-safe Droidspaces options")
    parser.add_argument("--record", default="", help="Optional output file to record applied Droidspaces kABI tag")
    args = parser.parse_args(argv)

    kernel_dir = Path(args.kernel_dir).resolve()
    if args.config_file:
        apply_kconfig(kernel_dir, Path(args.config_file).resolve())
        print(f"Droidspaces: enabled {len(ALL_GKI_CONFIGS)} ABI-safe GKI options in {args.config_file}")
        return 0

    tag = apply_kabi_patches(kernel_dir)
    print(f"Droidspaces: applied GKI kABI patches ({tag})")
    if args.record:
        rec = Path(args.record)
        rec.parent.mkdir(parents=True, exist_ok=True)
        rec.write_text(f"{tag}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
