import fs from "node:fs";
import path from "node:path";
import type { BuilderConfigState } from "./configs.ts";
import {
  loadDevice,
  parseManagers,
  resolvePatch,
  resolveSourceEntry,
} from "./planner.ts";

export interface PipelineStep {
  id: string;
  name: string;
  category: "setup" | "patch" | "build" | "package";
  stage: string;
  status: "run" | "skip";
  skipReason?: string;
  condition: string;
  env: Record<string, string>;
  description: string;
}

export interface PipelineResult {
  mode: "image-menu" | "image-only" | "full";
  steps: PipelineStep[];
  workflowYaml: string;
  buildStagePatch: string;
  cleanupYaml: string;
  deviceEnv: string;
  dependabotYaml: string;
  readmeMd: string;
}

export interface PipelineInput {
  device: string;
  kernelSource: string;
  sourceRef?: string;
  customType?: string;
  customSource?: string;
  customPath?: string;
  manager: string;
  managerRef?: string;
  susfs: string;
  nomount: string;
  toolchain: string;
  lto: string;
  buildScope: string;
  manifestJobs?: number;
  ccacheMaxSize?: string;
}

export function generateSplitPipeline(
  input: PipelineInput,
  config: BuilderConfigState
): PipelineResult {
  const device = loadDevice(input.device, config);
  const entry = resolveSourceEntry(input.kernelSource, input, config);
  const susfsPatch = resolvePatch("susfs", input.susfs, device, config);
  const nomountPatch = resolvePatch("nomount", input.nomount, device, config);
  const [rawManagers] = parseManagers(input.manager, config);

  const scope = (input.buildScope || "image-menu") as "image-menu" | "image-only" | "full";
  const managers =
    scope === "image-menu" ? rawManagers.filter((m) => m !== "none") : rawManagers;

  const builtinNomount = entry.builtin_nomount === true;
  const nomountWillRun = nomountPatch.enabled && !builtinNomount;
  const nomountSkipReason = !nomountPatch.enabled
    ? "nomount is set to none"
    : "source has builtin_nomount=true";

  const manifestJobs = Math.max(1, Math.min(8, Number(input.manifestJobs) || 4));
  const ccacheMaxSize = (input.ccacheMaxSize || "2G").trim() || "2G";

  const steps: PipelineStep[] = [
    {
      id: "prepare",
      name: "Prepare & Fetch Sources",
      category: "setup",
      stage: "prepare",
      status: "run",
      condition: "always (after matrix)",
      env: {
        BUILD_STAGE: "prepare",
        MANIFEST_FETCH_JOBS: String(manifestJobs),
        CCACHE_MAXSIZE: ccacheMaxSize,
      },
      description:
        `Resolve plan.env, install deps once, clone kernel/manifest (${manifestJobs}x parallel), restore toolchain, and export PATH/plan.env to GITHUB_PATH & GITHUB_ENV.`,
    },
  ];

  if (scope === "image-menu") {
    steps.push({
      id: "patch-nomount",
      name: "Patch NoMount",
      category: "patch",
      stage: "patch-nomount",
      status: nomountWillRun ? "run" : "skip",
      skipReason: nomountWillRun ? undefined : nomountSkipReason,
      condition: "inputs.build_scope == 'image-menu' && inputs.nomount != 'none'",
      env: {
        BUILD_STAGE: "patch-nomount",
        SKIP_APT: "1",
      },
      description:
        "Run NoMount setup script and enable CONFIG_NOMOUNT=y before building stock and manager variants.",
    });

    steps.push({
      id: "menu-stock",
      name: "Build Kernel (Stock)",
      category: "build",
      stage: "menu-stock",
      status: "run",
      condition: "inputs.build_scope == 'image-menu'",
      env: {
        BUILD_STAGE: "menu-stock",
        SKIP_APT: "1",
      },
      description:
        "Compile plain stock Image without any root manager (CONFIG_KSU=n) and record SHA1_STOCK baseline.",
    });

    const allKnownManagers = Object.keys(config.managers).filter((k) => k !== "none");
    for (const mgrKey of allKnownManagers) {
      const mgr = config.managers[mgrKey];
      const isSelected = managers.includes(mgrKey);

      steps.push({
        id: `menu-${mgrKey}`,
        name: `Build ${mgr.display}`,
        category: "build",
        stage: "menu-manager",
        status: isSelected ? "run" : "skip",
        skipReason: isSelected ? undefined : `${mgr.display} not selected`,
        condition: `inputs.build_scope == 'image-menu' && contains(format(',{0},', matrix.manager), ',${mgrKey},')`,
        env: {
          BUILD_STAGE: "menu-manager",
          STAGE_MANAGER: mgrKey,
          STAGE_SUSFS: "false",
          SKIP_APT: "1",
        },
        description: `Reset tree (keep out/), integrate ${mgr.display}, compile Image, and generate ${mgrKey}.p HDiffPatch diff.`,
      });

      const susfsSupported = Boolean(mgr.susfs);
      const susfsRuns = isSelected && susfsPatch.enabled && susfsSupported;
      let susfsSkipReason: string | undefined;
      if (!isSelected) susfsSkipReason = `${mgr.display} not selected`;
      else if (!susfsPatch.enabled) susfsSkipReason = "susfs is set to none";
      else if (!susfsSupported) susfsSkipReason = `${mgr.display} does not support SUSFS`;

      steps.push({
        id: `menu-${mgrKey}-susfs`,
        name: `Build ${mgr.display} + SUSFS`,
        category: "build",
        stage: "menu-manager",
        status: susfsRuns ? "run" : "skip",
        skipReason: susfsRuns ? undefined : susfsSkipReason,
        condition: `inputs.build_scope == 'image-menu' && inputs.susfs != 'none' && contains(format(',{0},', matrix.manager), ',${mgrKey},')`,
        env: {
          BUILD_STAGE: "menu-manager",
          STAGE_MANAGER: mgrKey,
          STAGE_SUSFS: "true",
          SKIP_APT: "1",
        },
        description: `Reset tree (keep out/), integrate ${mgr.display} + SUSFS patches, compile Image, and generate ${mgrKey}-susfs.p diff.`,
      });
    }

    steps.push({
      id: "menu-package",
      name: "Package AnyKernel3 Menu ZIP & Metadata",
      category: "package",
      stage: "menu-package",
      status: "run",
      condition: "inputs.build_scope == 'image-menu'",
      env: {
        BUILD_STAGE: "menu-package",
        SKIP_APT: "1",
      },
      description:
        "Render anykernel-patch.sh, pack stock Image + bs_patches/*.p into flashable ZIP, and write build-manifest.json.",
    });
  } else {
    const primaryMgrKey = managers[0] || "kernelsu";
    const primaryMgr = config.managers[primaryMgrKey];
    const susfsRuns =
      susfsPatch.enabled && primaryMgrKey !== "none" && Boolean(primaryMgr?.susfs);
    let susfsSkipReason: string | undefined;
    if (primaryMgrKey === "none") susfsSkipReason = "manager is none";
    else if (!susfsPatch.enabled) susfsSkipReason = "susfs is set to none";
    else if (!primaryMgr?.susfs) susfsSkipReason = `${primaryMgr?.display || primaryMgrKey} does not support SUSFS`;

    steps.push({
      id: "patch-nomount",
      name: "Patch NoMount",
      category: "patch",
      stage: "patch-nomount",
      status: nomountWillRun ? "run" : "skip",
      skipReason: nomountWillRun ? undefined : nomountSkipReason,
      condition: "inputs.build_scope != 'image-menu' && inputs.nomount != 'none'",
      env: {
        BUILD_STAGE: "patch-nomount",
        SKIP_APT: "1",
      },
      description: "Download and execute NoMount setup script and enable CONFIG_NOMOUNT=y.",
    });

    const singleBuiltinSusfs = primaryMgrKey !== "kernelsu";
    steps.push({
      id: "patch-susfs",
      name: `Patch SUSFS (${primaryMgr?.display || primaryMgrKey})`,
      category: "patch",
      stage: "patch-susfs",
      status: susfsRuns ? "run" : "skip",
      skipReason: susfsRuns ? undefined : susfsSkipReason,
      condition: "inputs.build_scope != 'image-menu' && inputs.susfs != 'none' && matrix.manager != 'none'",
      env: {
        BUILD_STAGE: "patch-susfs",
        STAGE_MANAGER: primaryMgrKey,
        STAGE_SUSFS: susfsRuns ? "true" : "false",
        STAGE_MANAGER_BUILTIN_SUSFS: singleBuiltinSusfs ? "true" : "false",
        SKIP_APT: "1",
      },
      description: singleBuiltinSusfs
        ? `Setup ${primaryMgr?.display || primaryMgrKey} (builtin KSU_SUSFS), fetch susfs4ksu, and apply kernel-side SUSFS patch only.`
        : "Setup KernelSU, fetch susfs4ksu branch/commit, and apply manager + kernel SUSFS patches.",
    });

    steps.push({
      id: "build-kernel",
      name: scope === "full" ? "Build Kernel, Modules & Package" : "Build Kernel & Package",
      category: "build",
      stage: "build-kernel",
      status: "run",
      condition: "inputs.build_scope != 'image-menu'",
      env: {
        BUILD_STAGE: "build-kernel",
        SKIP_APT: "1",
      },
      description:
        scope === "full"
          ? "Compile kernel Image, in-tree modules, DTBs, SM8450 techpack modules, and package AnyKernel3 ZIP."
          : "Compile kernel Image, package AnyKernel3 ZIP, and write build-manifest.json.",
    });
  }

  let readmeMd = "";
  try {
    readmeMd = fs.readFileSync(path.resolve(process.cwd(), "README.md"), "utf-8");
  } catch {
    readmeMd = "# Android Kernel Builder\n";
  }

  return {
    mode: scope,
    steps,
    workflowYaml: buildSplitWorkflowYaml(config, manifestJobs, ccacheMaxSize),
    buildStagePatch: buildShellStageGuide(manifestJobs, ccacheMaxSize),
    cleanupYaml: buildCleanupYaml(),
    deviceEnv: renderDeviceEnv(input.device, device),
    dependabotYaml: buildDependabotYaml(),
    readmeMd,
  };
}

function buildSplitWorkflowYaml(
  config: BuilderConfigState,
  manifestJobs: number,
  ccacheMaxSize: string
): string {
  const managerKeys = Object.keys(config.managers).filter((k) => k !== "none");

  const commonEnv = `        env:
          DEVICE: \${{ inputs.device }}
          KERNEL_NAME: \${{ inputs.kernel_name }}
          KERNEL_SOURCE: \${{ matrix.source }}
          SOURCE_REF: \${{ inputs.source_ref }}
          CUSTOM_TYPE: \${{ inputs.custom_type }}
          CUSTOM_SOURCE: \${{ inputs.custom_source }}
          CUSTOM_PATH: \${{ inputs.custom_path }}
          MANAGER: \${{ matrix.manager }}
          MANAGER_REF: \${{ inputs.manager_ref }}
          SUSFS_CHOICE: \${{ inputs.susfs }}
          NOMOUNT_CHOICE: \${{ inputs.nomount }}
          TOOLCHAIN: \${{ inputs.toolchain }}
          LTO: \${{ inputs.lto }}
          BUILD_SCOPE: \${{ inputs.build_scope }}
          USE_CCACHE: \${{ inputs.ccache }}
          CCACHE_MAXSIZE: "${ccacheMaxSize}"
          MANIFEST_FETCH_JOBS: "${manifestJobs}"
          JOBS_FORCE: "1"
          USE_UNAME_HASH: \${{ inputs.uname_hash }}
          USE_UNAME_RUN_ID: \${{ inputs.uname_run_id }}
          USE_UNAME_STYLE: \${{ inputs.uname_style }}`;

  const menuManagerSteps = managerKeys
    .map((key) => {
      const mgr = config.managers[key];
      const hasBuiltinSusfs = key !== "kernelsu";
      const condBase = `inputs.build_scope == 'image-menu' && contains(format(',{0},', matrix.manager), ',${key},')`;
      return `      - name: Build ${mgr.display}
        if: \${{ ${condBase} }}
${commonEnv}
          SKIP_APT: "1"
          BUILD_STAGE: menu-manager
          STAGE_MANAGER: ${key}
          STAGE_SUSFS: "false"
          STAGE_MANAGER_BUILTIN_SUSFS: "${hasBuiltinSusfs ? "true" : "false"}"
        run: bash scripts/build.sh

      - name: Build ${mgr.display} + SUSFS
        if: \${{ ${condBase} && inputs.susfs != 'none' }}
${commonEnv}
          SKIP_APT: "1"
          BUILD_STAGE: menu-manager
          STAGE_MANAGER: ${key}
          STAGE_SUSFS: "true"
          STAGE_MANAGER_BUILTIN_SUSFS: "${hasBuiltinSusfs ? "true" : "false"}"
        run: bash scripts/build.sh`;
    })
    .join("\n\n");

  return `# Split build & cache steps for .github/workflows/build-advanced.yml
# - Keep ccache separate from thinlto so the 10 GB cache cap doesn't evict the toolchain cache
# - Warn early if someone picks lto=full together with image-menu
# - Break Build into separate steps so it's obvious right away which stage failed

      # Put this in the "Plan" job before Expand matrix:
      - name: Warn on full LTO in image-menu mode
        if: \${{ inputs.build_scope == 'image-menu' && inputs.lto == 'full' }}
        run: echo "::warning::lto=full with image-menu gets heavy on runner RAM and time; lto=thin is recommended."

      # Replace the Restore ccache step in the "build" job with a tighter cache key:
      - name: Restore ccache
        if: \${{ inputs.ccache }}
        uses: actions/cache@v6
        with:
          path: /home/runner/.ccache
          key: ccache-v2-\${{ runner.os }}-\${{ inputs.device }}-\${{ matrix.source }}-\${{ github.run_id }}-\${{ strategy.job-index }}
          restore-keys: |
            ccache-v2-\${{ runner.os }}-\${{ inputs.device }}-\${{ matrix.source }}-

      # Replace the single "- name: Build" step with the split steps below:
      - name: Prepare & Fetch
${commonEnv}
          BUILD_STAGE: prepare
        run: bash scripts/build.sh

      # --- Single build modes (image-only / full) ---
      - name: Patch NoMount
        if: \${{ inputs.build_scope != 'image-menu' && inputs.nomount != 'none' }}
${commonEnv}
          SKIP_APT: "1"
          BUILD_STAGE: patch-nomount
        run: bash scripts/build.sh

      - name: Patch SUSFS
        if: \${{ inputs.build_scope != 'image-menu' && inputs.susfs != 'none' && matrix.manager != 'none' }}
${commonEnv}
          SKIP_APT: "1"
          BUILD_STAGE: patch-susfs
          STAGE_MANAGER: \${{ matrix.manager }}
          STAGE_SUSFS: "true"
          STAGE_MANAGER_BUILTIN_SUSFS: \${{ matrix.manager != 'kernelsu' && matrix.manager != 'ksu' }}
        run: bash scripts/build.sh

      - name: Build Kernel
        if: \${{ inputs.build_scope != 'image-menu' }}
${commonEnv}
          SKIP_APT: "1"
          BUILD_STAGE: build-kernel
        run: bash scripts/build.sh

      # --- Menu mode (image-menu, Advanced & Custom) ---
      - name: Patch NoMount
        if: \${{ inputs.build_scope == 'image-menu' && inputs.nomount != 'none' }}
${commonEnv}
          SKIP_APT: "1"
          BUILD_STAGE: patch-nomount
        run: bash scripts/build.sh

      - name: Build Kernel (Stock)
        if: \${{ inputs.build_scope == 'image-menu' }}
${commonEnv}
          SKIP_APT: "1"
          BUILD_STAGE: menu-stock
        run: bash scripts/build.sh

${menuManagerSteps}

      - name: Package Menu ZIP & Metadata
        if: \${{ inputs.build_scope == 'image-menu' }}
${commonEnv}
          SKIP_APT: "1"
          BUILD_STAGE: menu-package
        run: bash scripts/build.sh`;
}

function buildShellStageGuide(manifestJobs: number, ccacheMaxSize: string): string {
  return `#!/usr/bin/env bash
# Stage dispatcher (BUILD_STAGE) & parallel manifest clone helper for scripts/build.sh.
# Merge these helpers into your existing scripts/build.sh right after sourcing plan.env
# (keep your existing install_deps, fetch_tree, setup_toolchain, and build helpers).
# Defaults to "all" when BUILD_STAGE isn't set so local builds still run end-to-end.

BUILD_STAGE="\${BUILD_STAGE:-all}"
STAGE_MANAGER="\${STAGE_MANAGER:-}"
STAGE_SUSFS="\${STAGE_SUSFS:-false}"
STAGE_MANAGER_BUILTIN_SUSFS="\${STAGE_MANAGER_BUILTIN_SUSFS:-false}"
MANIFEST_FETCH_JOBS="\${MANIFEST_FETCH_JOBS:-${manifestJobs}}"
CCACHE_MAXSIZE="\${CCACHE_MAXSIZE:-${ccacheMaxSize}}"

# Clone manifest projects in parallel to speed up Prepare & Fetch
clone_manifest_projects_parallel() {
  local rows_file="$1"
  export -f clone_ref die log
  export SRC RELEASE

  xargs -P "\${MANIFEST_FETCH_JOBS}" -I {} bash -c '
    IFS=$'\''\\t'\'' read -r url rev dest_rel <<< "$1"
    dest="$(safe_join "\${SRC}/tree" "\${dest_rel}")"
    clone_ref "\${url}" "\${dest}" "\${rev}"
  ' _ {} < <(awk -F'\t' '{print $1 "\\t" $2 "\\t" $3}' "\${rows_file}")

  # Record every project commit into project-commits.tsv once all clones finish
  while IFS=$'\t' read -r url rev dest_rel; do
    dest="$(safe_join "\${SRC}/tree" "\${dest_rel}")"
    record_project_commit "\${url}" "\${rev}" "\${dest_rel}" "\${dest}"
  done < "\${rows_file}"
}

persist_stage_env() {
  if [[ -n "\${GITHUB_ENV:-}" && -f "\${RELEASE}/plan.env" ]]; then
    # Export Clang to GITHUB_PATH so later steps find it without re-running setup
    if [[ -n "\${TOOLCHAIN_BIN:-}" && -d "\${TOOLCHAIN_BIN}" ]]; then
      printf '%s\n' "\${TOOLCHAIN_BIN}" >> "\${GITHUB_PATH}"
    fi
    printf 'AK3_STYLE=%s\nBUILD_SCOPE=%s\n' "\${AK3_STYLE}" "\${BUILD_SCOPE}" >> "\${GITHUB_ENV}"
  fi
}

# Only apply 10_enable_susfs_for_ksu.patch when the manager doesn't ship builtin KSU_SUSFS
# (kernelsu-next dev-susfs, sukisu-nova builtin, and bakasu main already include it).
apply_susfs_for_manager_if_needed() {
  if [[ "\${STAGE_SUSFS}" != "true" && "\${SUSFS_ENABLED:-false}" != "true" ]]; then
    return 0
  fi
  apply_kernel_susfs_patch
  if [[ "\${STAGE_MANAGER_BUILTIN_SUSFS}" != "true" ]]; then
    apply_manager_susfs_patch
  else
    log "Skipping manager-side SUSFS patch (builtin in \${STAGE_MANAGER:-selected manager})"
  fi
}

case "\${BUILD_STAGE}" in
  all)
    # Standard full local pipeline
    ;;
  prepare)
    install_deps
    fetch_tree
    setup_toolchain
    if [[ "\${AK3_STYLE}" == "patch-menu" ]]; then
      setup_hdiffpatch
    fi
    persist_stage_env
    ;;
  patch-nomount)
    apply_nomount_if_enabled
    ;;
  patch-susfs)
    setup_selected_manager_if_needed
    apply_susfs_for_manager_if_needed
    ;;
  build-kernel)
    setup_selected_manager_if_needed
    configure_and_compile_kernel
    package_single_ak3_and_metadata
    ;;
  menu-stock)
    build_menu_stock_image
    ;;
  menu-manager)
    [[ -n "\${STAGE_MANAGER}" ]] || die "BUILD_STAGE=menu-manager requires STAGE_MANAGER"
    reset_kernel_tree_keep_out
    apply_nomount_if_enabled
    build_menu_variant "\${STAGE_MANAGER}" "\${STAGE_SUSFS}" "\${STAGE_MANAGER_BUILTIN_SUSFS}"
    ;;
  menu-package)
    package_menu_ak3_and_metadata
    ;;
  *)
    die "Unknown BUILD_STAGE '\${BUILD_STAGE}'"
    ;;
esac`;
}

function buildCleanupYaml(): string {
  return `name: Prune Old Caches

on:
  schedule:
    - cron: "0 4 * * *"
  workflow_dispatch:

permissions:
  actions: write

jobs:
  prune-ccache:
    name: Keep latest ccache & protect toolchain cache
    runs-on: ubuntu-24.04
    steps:
      - name: Remove older ccache entries
        env:
          GH_TOKEN: \${{ github.token }}
          REPO: \${{ github.repository }}
        run: |
          python3 - <<'PY'
          import json
          import os
          import re
          import subprocess

          repo = os.environ["REPO"]
          data = json.loads(subprocess.check_output(
              ["gh", "api", f"/repos/{repo}/actions/caches?per_page=100"], text=True
          ))
          caches = data.get("actions_caches", [])

          # Leave toolchain-v1-* untouched; only prune older ccache entries per device & source
          grouped = {}
          for item in caches:
              key = item.get("key", "")
              m = re.match(r"^(ccache-v\\d+-[^-]+-[^-]+-[^-]+)-", key)
              if not m:
                  continue
              grouped.setdefault(m.group(1), []).append(item)

          for prefix, items in grouped.items():
              items.sort(key=lambda x: x.get("last_accessed_at", ""), reverse=True)
              for stale in items[1:]:
                  cid = stale["id"]
                  print(f"Removing stale cache {stale['key']} ({cid})")
                  subprocess.run(
                      ["gh", "api", "-X", "DELETE", f"/repos/{repo}/actions/caches/{cid}"],
                      check=False,
                  )
          PY`;
}

function renderDeviceEnv(key: string, device: {
  ARCH: string;
  DEVICE_NAME_1: string;
  DEVICE_NAME_2: string;
  KERNEL_NAME?: string;
  DEFCONFIG_SINGLE: string;
  GKI_FRAGMENTS: string;
  SUSFS_BRANCH: string;
  ANYKERNEL_REPO: string;
  ANYKERNEL_REF: string;
  KBUILD_BUILD_USER: string;
  KBUILD_BUILD_HOST: string;
}): string {
  return `# Device preset for config/devices/${key}.env (make sure this stays committed in git)
ARCH=${device.ARCH}
DEVICE_NAME_1=${device.DEVICE_NAME_1}
DEVICE_NAME_2=${device.DEVICE_NAME_2}
KERNEL_NAME=${device.KERNEL_NAME || ""}
DEFCONFIG_SINGLE=${device.DEFCONFIG_SINGLE}
GKI_FRAGMENTS="${device.GKI_FRAGMENTS}"
SUSFS_BRANCH=${device.SUSFS_BRANCH}
ANYKERNEL_REPO=${device.ANYKERNEL_REPO}
ANYKERNEL_REF=${device.ANYKERNEL_REF}
KBUILD_BUILD_USER=${device.KBUILD_BUILD_USER}
KBUILD_BUILD_HOST=${device.KBUILD_BUILD_HOST}
`;
}

function buildDependabotYaml(): string {
  return `# .github/dependabot.yml
# Keeps GitHub Actions (checkout, cache, upload-artifact) up to date automatically.
# Kernel, manager, and toolchain versions remain manually pinned in config/*.json.
version: 2
updates:
  - package-ecosystem: "github-actions"
    directory: "/"
    schedule:
      interval: "weekly"
    open-pull-requests-limit: 5
    commit-message:
      prefix: "ci"`;
}
