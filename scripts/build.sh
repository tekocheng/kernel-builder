#!/usr/bin/env bash
# Build one flashable marble (or other device) kernel.
# Inputs are environment variables. See README.md.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"

BUILD_STAGE="${BUILD_STAGE:-all}"
STAGE_MANAGER="${STAGE_MANAGER:-}"
STAGE_SUSFS="${STAGE_SUSFS:-false}"
STAGE_MANAGER_BUILTIN_SUSFS="${STAGE_MANAGER_BUILTIN_SUSFS:-false}"
MANIFEST_FETCH_JOBS="${MANIFEST_FETCH_JOBS:-4}"

DEVICE="${DEVICE:-marble}"
KERNEL_NAME="${KERNEL_NAME:-}"
UNAME_HASH="${UNAME_HASH:-true}"
UNAME_RUN_ID="${UNAME_RUN_ID:-auto}"
USE_UNAME_HASH="${USE_UNAME_HASH:-${UNAME_HASH}}"
USE_UNAME_RUN_ID="${USE_UNAME_RUN_ID:-${UNAME_RUN_ID}}"
USE_UNAME_STYLE="${USE_UNAME_STYLE:-default}"
case "${USE_UNAME_STYLE}" in
  default|aospa) ;;
  *) echo "USE_UNAME_STYLE must be default or aospa, not '${USE_UNAME_STYLE}'" >&2; exit 1 ;;
esac
BUILTIN_NOMOUNT="${BUILTIN_NOMOUNT:-false}"
KERNEL_SOURCE="${KERNEL_SOURCE:-aosp}"
SOURCE_REF="${SOURCE_REF:-}"
# kernel_source=custom: where to fetch from (see Build Kernel Custom)
CUSTOM_TYPE="${CUSTOM_TYPE:-manifest}"
CUSTOM_SOURCE="${CUSTOM_SOURCE:-}"
CUSTOM_PATH="${CUSTOM_PATH:-}"
MANAGER="${MANAGER:-kernelsu}"
MANAGER_REF="${MANAGER_REF:-}"
MANAGER_REF_INPUT="${MANAGER_REF}"
# Date in the ZIP file names (YYYYMMDD). BUILD_TZ picks the time zone; BUILD_DATE sets the date itself.
BUILD_DATE="${BUILD_DATE:-$(TZ="${BUILD_TZ:-Asia/Makassar}" date +%Y%m%d)}"
# none, or a channel from config/patch.json. The old true and false still work.
SUSFS_CHOICE="${SUSFS_CHOICE:-true}"
NOMOUNT_CHOICE="${NOMOUNT_CHOICE:-${NOMOUNT:-false}}"
ENABLE_DROIDSPACES="${ENABLE_DROIDSPACES:-false}"
EXTRA_KCONFIG="${EXTRA_KCONFIG:-}"
TOOLCHAIN="${TOOLCHAIN:-auto}"
LTO="${LTO:-thin}"
BUILD_SCOPE="${BUILD_SCOPE:-image-only}"
USE_CCACHE="${USE_CCACHE:-true}"
TOOLCHAIN_URL="${TOOLCHAIN_URL:-}"
TOOLCHAIN_SHA256="${TOOLCHAIN_SHA256:-}"
# kernel-only: one Image per ZIP (default). patch-menu: stock Image plus ksu/susfs diffs and a Vol+/Vol- menu.
# The workflow selects patch-menu with build_scope=image-menu (GitHub allows at most 25 dispatch inputs).
AK3_STYLE="${AK3_STYLE:-kernel-only}"
# hdiffz/hpatchz come from the official HDiffPatch release ZIP. v4.12.x is the generation of the hpatchz
# in ak3/tools-extra (from the Bouquet Kernel ZIP).
HDIFFPATCH_VERSION="${HDIFFPATCH_VERSION:-v4.12.2}"
# SHA-256 of hdiffpatch_v4.12.2_bin_linux64.zip. It applies only to that version; set HDIFFPATCH_SHA256 to
# pin another version, or to an empty value to turn the check off.
if [[ -z "${HDIFFPATCH_SHA256+x}" ]]; then
  if [[ "${HDIFFPATCH_VERSION}" == "v4.12.2" ]]; then
    HDIFFPATCH_SHA256="432886341e6099adeb5223427454e9bc0b565f81edfbe2e3387f804611c07e4a"
  else
    HDIFFPATCH_SHA256=""
  fi
fi

SRC="${ROOT}/src"
RELEASE="${ROOT}/release"
mkdir -p "${SRC}"

log() { printf '%s\n' "$*"; }
die() {
  if [[ -n "${RELEASE:-}" && -d "${RELEASE}" ]]; then
    printf '::error::%s\n' "$*" >> "${RELEASE}/build-error.log" 2>/dev/null || true
  fi
  printf '::error::%s\n' "$*" >&2
  exit 1
}

# shellcheck source=scripts/techpack.sh
source "${ROOT}/scripts/techpack.sh"
# shellcheck source=scripts/lib/common.sh
source "${ROOT}/scripts/lib/common.sh"
# shellcheck source=scripts/lib/fetch.sh
source "${ROOT}/scripts/lib/fetch.sh"
# shellcheck source=scripts/lib/patches.sh
source "${ROOT}/scripts/lib/patches.sh"
# shellcheck source=scripts/lib/compile.sh
source "${ROOT}/scripts/lib/compile.sh"
# shellcheck source=scripts/lib/package.sh
source "${ROOT}/scripts/lib/package.sh"
# shellcheck source=scripts/lib/menu.sh
source "${ROOT}/scripts/lib/menu.sh"

if [[ -n "${GITHUB_OUTPUT:-}" && "${MATRIX_ONLY:-}" == "1" ]]; then
  python3 "${ROOT}/scripts/plan.py" matrix \
    --device "${DEVICE}" \
    --kernel-source "${KERNEL_SOURCE}" \
    --source-ref "${SOURCE_REF}" \
    --custom-type "${CUSTOM_TYPE}" \
    --custom-source "${CUSTOM_SOURCE}" \
    --custom-path "${CUSTOM_PATH}" \
    --manager "${MANAGER}" \
    --manager-ref "${MANAGER_REF}" \
    --toolchain "${TOOLCHAIN}" \
    --build-scope "${BUILD_SCOPE}" \
    --github-output "${GITHUB_OUTPUT}"
  exit 0
fi

STAGE_ENV_FILE="${SRC}/stage.env"
if [[ "${BUILD_STAGE}" == "all" || "${BUILD_STAGE}" == "prepare" || ! -f "${RELEASE}/plan.env" ]]; then
  # Never let files from a previous local build leak into this run's artifact.
  rm -rf "${RELEASE}"
  mkdir -p "${RELEASE}"
  rm -f "${STAGE_ENV_FILE}" "${SRC}/.ccache-zeroed"

  python3 "${ROOT}/scripts/plan.py" write-plan \
    --device "${DEVICE}" \
    --kernel-name "${KERNEL_NAME}" \
    --kernel-source "${KERNEL_SOURCE}" \
    --source-ref "${SOURCE_REF}" \
    --custom-type "${CUSTOM_TYPE}" \
    --custom-source "${CUSTOM_SOURCE}" \
    --custom-path "${CUSTOM_PATH}" \
    --manager "${MANAGER}" \
    --manager-ref "${MANAGER_REF}" \
    --susfs "${SUSFS_CHOICE}" \
    --nomount "${NOMOUNT_CHOICE}" \
    --droidspaces "${ENABLE_DROIDSPACES}" \
    --extra-kconfig "${EXTRA_KCONFIG}" \
    --toolchain "${TOOLCHAIN}" \
    --lto "${LTO}" \
    --build-scope "${BUILD_SCOPE}" \
    --ccache "${USE_CCACHE}" \
    --uname-hash "${USE_UNAME_HASH}" \
    --uname-run-id "${USE_UNAME_RUN_ID}" \
    --build-boot-img "${BUILD_BOOT_IMG:-false}" \
    --out "${RELEASE}/plan.env"
fi

redact_plan_artifact() {
  if [[ -f "${RELEASE}/plan.env" ]]; then
    python3 "${ROOT}/scripts/redact_plan.py" "${RELEASE}/plan.env" || \
      log "::warning::Could not redact toolchain URL from release/plan.env"
  fi
}
# Redact even when a later build step fails and Actions uploads artifacts with if: always().
trap redact_plan_artifact EXIT

set -a
# shellcheck disable=SC1090,SC1091
source "${RELEASE}/plan.env"
if [[ "${BUILD_STAGE}" != "all" && "${BUILD_STAGE}" != "prepare" && -f "${STAGE_ENV_FILE}" ]]; then
  # shellcheck disable=SC1090
  source "${STAGE_ENV_FILE}"
fi
set +a
if [[ "${BUILD_SCOPE}" == "image-menu" ]]; then
  AK3_STYLE="patch-menu"
  BUILD_SCOPE="image-only"
fi
case "${AK3_STYLE}" in
  kernel-only|patch-menu) ;;
  *) die "Bad AK3_STYLE '${AK3_STYLE}'. Use kernel-only or patch-menu." ;;
esac

if [[ "${LTO}" == "full" && "${RESOLVE_ONLY:-}" != "1" ]]; then
  case "${BUILD_STAGE}" in
    all|build-kernel|menu-stock|menu-manager|menu-package)
      mem_kb="$(awk '/^(MemTotal|SwapTotal):/ {sum += $2} END {print sum + 0}' /proc/meminfo 2>/dev/null || echo 0)"
      if (( mem_kb < 30 * 1024 * 1024 )); then
        log "::warning::LTO=full needs about 30 GB of RAM plus swap (this machine has $((mem_kb / 1024 / 1024)) GB). Using thin instead."
        LTO="thin"
      fi
      ;;
  esac
fi

log "Plan: ${SOURCE_DISPLAY} (${SOURCE_KEY}) ${FETCH} + ${MANAGER_DISPLAY} susfs=${ENABLE_SUSFS} nomount=${ENABLE_NOMOUNT} droidspaces=${ENABLE_DROIDSPACES} name=${KERNEL_NAME:-default} toolchain=${TOOLCHAIN} lto=${LTO} scope=${BUILD_SCOPE}"
if [[ "${RESOLVE_ONLY:-}" == "1" ]]; then
  redact_plan_artifact
  cat "${RELEASE}/plan.env"
  exit 0
fi

case "${BUILD_STAGE}" in
  all)
    BUILD_START_EPOCH="${BUILD_START_EPOCH:-$(date +%s)}"
    install_deps
    fetch_tree
    resolve_defconfig_if_auto
    fetch_toolchain
    if [[ "${AK3_STYLE}" == "patch-menu" ]]; then
      build_patch_variants
      package_patch_zip
    else
      apply_manager
      apply_susfs
      record_manager_commit
      apply_nomount
      apply_droidspaces
      apply_custom_patches
      make_kernel
      record_manager_version
      package_zip
    fi
    ;;
  prepare)
    BUILD_START_EPOCH="$(date +%s)"
    install_deps
    fetch_tree
    resolve_defconfig_if_auto
    fetch_toolchain
    persist_stage_env
    ;;
  patch-nomount)
    apply_nomount
    ;;
  patch-droidspaces)
    apply_droidspaces
    ;;
  patch-susfs)
    apply_manager
    record_manager_commit
    apply_susfs
    ;;
  build-kernel)
    if [[ "${ENABLE_SUSFS}" != "true" || "${MANAGER}" == "none" ]]; then
      if [[ ! -s "${RELEASE}/manager-commit.txt" ]]; then
        apply_manager
        record_manager_commit
      fi
    fi
    apply_custom_patches
    make_kernel
    record_manager_version
    package_zip
    ;;
  config-check)
    if [[ "${ENABLE_SUSFS}" != "true" || "${MANAGER}" == "none" ]]; then
      if [[ ! -s "${RELEASE}/manager-commit.txt" ]]; then
        apply_manager
        record_manager_commit
      fi
    fi
    apply_custom_patches
    CONFIG_ONLY="1" make_kernel
    ;;
  menu-stock)
    menu_stock_stage
    ;;
  menu-manager)
    menu_manager_stage "${STAGE_MANAGER}" "${STAGE_SUSFS}"
    ;;
  menu-package)
    menu_package_stage
    ;;
  *)
    die "Unknown BUILD_STAGE '${BUILD_STAGE}'"
    ;;
esac
log "Done"
