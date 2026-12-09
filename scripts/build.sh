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
USE_UNAME_HASH="${USE_UNAME_HASH:-true}"
USE_UNAME_RUN_ID="${USE_UNAME_RUN_ID:-auto}"
USE_UNAME_STYLE="${USE_UNAME_STYLE:-default}"
case "${USE_UNAME_STYLE}" in
  default|aospa) ;;
  *) echo "USE_UNAME_STYLE must be default or aospa, not '${USE_UNAME_STYLE}'" >&2; exit 1 ;;
esac
BUILTIN_NOMOUNT="${BUILTIN_NOMOUNT:-false}"
KERNEL_SOURCE="${KERNEL_SOURCE:-aosp}"
SOURCE_REF="${SOURCE_REF:-}"
# kernel_source=custom: where to fetch from (see Build Kernel Advanced)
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

if [[ "${LTO}" == "full" ]]; then
  mem_kb="$(awk '/^(MemTotal|SwapTotal):/ {sum += $2} END {print sum + 0}' /proc/meminfo 2>/dev/null || echo 0)"
  if (( mem_kb < 30 * 1024 * 1024 )); then
    log "::warning::LTO=full needs about 30 GB of RAM plus swap (this machine has $((mem_kb / 1024 / 1024)) GB). Using thin instead."
    LTO="thin"
  fi
fi

log "Plan: ${SOURCE_DISPLAY} (${SOURCE_KEY}) ${FETCH} + ${MANAGER_DISPLAY} susfs=${ENABLE_SUSFS} nomount=${ENABLE_NOMOUNT} droidspaces=${ENABLE_DROIDSPACES} name=${KERNEL_NAME:-default} toolchain=${TOOLCHAIN} lto=${LTO} scope=${BUILD_SCOPE}"
if [[ "${RESOLVE_ONLY:-}" == "1" ]]; then
  redact_plan_artifact
  cat "${RELEASE}/plan.env"
  exit 0
fi

sudo_cmd() {
  if [[ "$(id -u)" -eq 0 ]]; then
    "$@"
  elif command -v sudo >/dev/null 2>&1; then
    sudo "$@"
  else
    "$@"
  fi
}

install_deps() {
  if [[ "${SKIP_APT:-}" == "1" ]]; then
    return
  fi
  sudo_cmd apt-get update
  sudo_cmd apt-get install -y --no-install-recommends \
    bc bison build-essential ca-certificates ccache cpio curl file flex \
    git jq kmod libelf-dev libncurses-dev libssl-dev patch python3 python-is-python3 rsync \
    unzip xz-utils zip zstd device-tree-compiler
}
git_fetch_retry() {
  local dir="$1" depth="$2" target="$3" attempt
  for attempt in 1 2 3; do
    if git -C "${dir}" fetch --depth "${depth}" -q origin "${target}"; then
      return 0
    fi
    if (( attempt < 3 )); then
      log "::warning::git fetch (${target}) attempt ${attempt}/3 failed; retrying..."
      sleep $((attempt * 3))
    fi
  done
  return 1
}

clone_ref() {
  local url="$1" dest="$2" ref="$3" depth="${4:-1}"
  local branch="${ref#refs/heads/}"
  [[ -n "${url}" && -n "${ref}" ]] || die "clone_ref needs both a URL and a revision"
  rm -rf "${dest}"
  mkdir -p "$(dirname "${dest}")"
  git init -q "${dest}"
  git -C "${dest}" remote add origin "${url}"
  if git_fetch_retry "${dest}" "${depth}" "${branch}"; then
    git -C "${dest}" checkout -q --detach FETCH_HEAD
    return
  fi
  if [[ "${branch}" != "${ref}" ]] && git_fetch_retry "${dest}" "${depth}" "${ref}"; then
    git -C "${dest}" checkout -q --detach FETCH_HEAD
    return
  fi
  die "Unable to fetch ${url} @ ${ref}"
}

record_kernel_changelog() {
  local repo_dir="$1" out_file="$2" limit="${3:-8}"
  local log_lines=""
  log_lines="$(git -C "${repo_dir}" log --no-merges -n "${limit}" --pretty=format:'%h %s' 2>/dev/null || true)"
  if [[ -z "${log_lines}" ]]; then
    log_lines="$(git -C "${repo_dir}" log -n "${limit}" --pretty=format:'%h %s' 2>/dev/null || true)"
  fi
  if [[ -n "${log_lines}" ]]; then
    printf '%s\n' "${log_lines}" > "${out_file}"
  fi
}

safe_join() {
  # Resolve a path and ensure it remains beneath the supplied checkout root.
  python3 - "$1" "$2" <<'PYSAFEJOIN'
import os, sys
base = os.path.realpath(sys.argv[1])
path = os.path.realpath(os.path.join(base, sys.argv[2]))
try:
    inside = os.path.commonpath((base, path)) == base
except ValueError:
    inside = False
if not inside:
    print(f"::error::Path escapes checkout root: {sys.argv[2]}", file=sys.stderr)
    raise SystemExit(1)
print(path)
PYSAFEJOIN
}

record_project_commit() {
  local url="$1" ref="$2" path="$3" directory="$4" commit
  commit="$(git -C "${directory}" rev-parse HEAD)"
  printf '%s\t%s\t%s\t%s\n' "${path}" "${url}" "${ref}" "${commit}" >> "${RELEASE}/project-commits.tsv"
}

github_url() {
  local repo="$1"
  if [[ "${repo}" == https://* || "${repo}" == ssh://* || "${repo}" == git://* || "${repo}" == git@* ]]; then
    printf '%s\n' "${repo}"
  else
    printf 'https://github.com/%s.git\n' "${repo}"
  fi
}

# AOSPA's own build script names its kernel -<branch>-<kernel 10 hex>-m<modules 8 hex>-d<devicetrees 8 hex>
# (for example 5.10.272-calcite-4512be1ce8-ma71cee43-d3c821dc3). Both helpers read the commits recorded while the
# manifest projects were cloned, and print nothing when something is missing.
aospa_uname_suffix() {
  local tsv="${RELEASE}/project-commits.tsv" kernel modules devicetrees
  [[ -s "${tsv}" ]] || return 0
  kernel="$(awk -F'\t' -v p="${KERNEL_PATH}" '$1 == p { print substr($4, 1, 10); exit }' "${tsv}")"
  modules="$(awk -F'\t' '$1 ~ /sm8450-modules$/ { print substr($4, 1, 8); exit }' "${tsv}")"
  devicetrees="$(awk -F'\t' '$1 ~ /sm8450-devicetrees$/ { print substr($4, 1, 8); exit }' "${tsv}")"
  if [[ -n "${kernel}" && -n "${modules}" && -n "${devicetrees}" ]]; then
    printf -- '-%s-m%s-d%s' "${kernel}" "${modules}" "${devicetrees}"
  fi
}

aospa_kernel_name() {
  local tsv="${RELEASE}/project-commits.tsv" name
  [[ -s "${tsv}" ]] || return 0
  name="$(awk -F'\t' -v p="${KERNEL_PATH}" '$1 == p { n = $3; sub(/.*\//, "", n); print n; exit }' "${tsv}")"
  # A branch name only: a commit id would make a poor kernel name.
  if [[ "${name}" =~ ^[A-Za-z0-9._-]+$ && ! "${name}" =~ ^[0-9a-f]{40}$ ]]; then
    printf '%s' "${name}"
  fi
}

fetch_tree() {
  : > "${RELEASE}/project-commits.tsv"
  if [[ "${FETCH}" == "manifest" ]]; then
    local manifest_url manifest_xml
    manifest_url="$(github_url "${MANIFEST_REPO}")"
    log "Manifest ${manifest_url} @ ${MANIFEST_REF}"
    # Manifest projects removed upstream must not survive from an earlier local build.
    rm -rf "${SRC}/tree"
    mkdir -p "${SRC}/tree"
    clone_ref "${manifest_url}" "${SRC}/manifest" "${MANIFEST_REF}"
    git -C "${SRC}/manifest" rev-parse HEAD > "${RELEASE}/manifest-commit.txt"
    manifest_xml="$(safe_join "${SRC}/manifest" "${MANIFEST_FILE}")"
    python3 "${ROOT}/scripts/plan.py" manifest \
      --xml "${manifest_xml}" \
      --root "${SRC}/manifest" \
      --skip "${MANIFEST_SKIP}" \
      --kernel-path "${KERNEL_PATH}" \
      --kernel-ref "${SOURCE_REF_OVERRIDE}" \
      > "${RELEASE}/projects.tsv"
    clone_manifest_project_row() {
      local url="$1" rev="$2" path="$3" project_dir depth="1"
      project_dir="$(safe_join "${SRC}/tree" "${path}")"
      [[ "${path}" == "${KERNEL_PATH}" ]] && depth="10"
      log "Clone ${url} @ ${rev} -> ${path}"
      clone_ref "${url}" "${project_dir}" "${rev}" "${depth}"
    }
    export -f clone_manifest_project_row clone_ref git_fetch_retry safe_join log die
    export SRC ROOT RELEASE KERNEL_PATH
    xargs -P "${MANIFEST_FETCH_JOBS}" -I {} bash -c '
      set -euo pipefail
      IFS=$'"'"'\t'"'"' read -r u r p <<< "$1"
      [[ -n "${u}" ]] || exit 0
      clone_manifest_project_row "${u}" "${r}" "${p}"
    ' _ {} < "${RELEASE}/projects.tsv"
    while IFS=$'\t' read -r url rev path; do
      [[ -n "${url}" ]] || continue
      local project_dir
      project_dir="$(safe_join "${SRC}/tree" "${path}")"
      record_project_commit "${url}" "${rev}" "${path}" "${project_dir}"
    done < "${RELEASE}/projects.tsv"
    KERNEL_DIR="$(safe_join "${SRC}/tree" "${KERNEL_PATH}")"
  else
    local kernel_url
    kernel_url="$(github_url "${KERNEL_REPO}")"
    log "Kernel ${kernel_url} @ ${KERNEL_REF}"
    clone_ref "${kernel_url}" "${SRC}/kernel" "${KERNEL_REF}" "10"
    KERNEL_DIR="$(safe_join "${SRC}/kernel" "${KERNEL_PATH}")"
    record_project_commit "${kernel_url}" "${KERNEL_REF}" "${KERNEL_PATH}" "${SRC}/kernel"
    if [[ -s "${RELEASE}/extra.tsv" ]]; then
      while IFS=$'\t' read -r repo ref dest; do
        [[ -n "${repo}" ]] || continue
        local abs extra_url
        abs="$(safe_join "${SRC}" "${KERNEL_DIR}/${dest}")"
        extra_url="$(github_url "${repo}")"
        log "Extra ${extra_url} @ ${ref} -> ${abs}"
        clone_ref "${extra_url}" "${abs}" "${ref}"
        record_project_commit "${extra_url}" "${ref}" "${dest}" "${abs}"
      done < "${RELEASE}/extra.tsv"
    fi
  fi
  [[ -f "${KERNEL_DIR}/Makefile" ]] || die "Kernel Makefile not found at ${KERNEL_DIR}"
  git -C "${KERNEL_DIR}" rev-parse HEAD > "${RELEASE}/kernel-commit.txt"
  record_kernel_changelog "${KERNEL_DIR}" "${RELEASE}/kernel-changelog.txt" 8
  log "Kernel tree: ${KERNEL_DIR}"
}

resolve_defconfig_if_auto() {
  if [[ "${DEFCONFIG_MODE}" != "auto" ]]; then
    return
  fi
  local fragment cfg_root="${KERNEL_DIR}/arch/${ARCH}/configs"
  local ok=1
  for fragment in ${GKI_FRAGMENTS}; do
    [[ -f "${cfg_root}/${fragment}" ]] || ok=0
  done
  if [[ "${ok}" == "1" && -n "${GKI_FRAGMENTS}" && -f "${cfg_root}/gki_defconfig" ]]; then
    DEFCONFIG_MODE="gki_fragments"
  elif [[ -n "${DEFCONFIG_SINGLE}" && -f "${cfg_root}/${DEFCONFIG_SINGLE}" ]]; then
    DEFCONFIG_MODE="single"
  elif [[ -f "${cfg_root}/gki_defconfig" ]]; then
    DEFCONFIG_MODE="single"
    DEFCONFIG_SINGLE="gki_defconfig"
  else
    die "Could not detect a defconfig under ${cfg_root}. Set defconfig_mode in the source entry."
  fi
  log "Auto defconfig mode: ${DEFCONFIG_MODE} (${DEFCONFIG_SINGLE:-fragments})"
}

fetch_toolchain_git() {
  # Official Google clang: one directory out of the AOSP prebuilts repository, same as the AOSPA builders.
  local dir="${ROOT}/toolchains/${TOOLCHAIN}" tmp="${SRC}/toolchain-git" commit
  local cache_identity cached_identity=""
  cache_identity="$(printf '%s\n%s\n%s\n' "${TOOLCHAIN_GIT}" "${TOOLCHAIN_GIT_BRANCH}" "${TOOLCHAIN_GIT_DIR}" | sha256sum | awk '{print $1}')"
  [[ -f "${dir}/.identity" ]] && cached_identity="$(tr -d '[:space:]' < "${dir}/.identity")"
  if [[ -x "${dir}/bin/clang" && "${cached_identity}" != "${cache_identity}" ]]; then
    log "Cached ${TOOLCHAIN} was created from a different git source; fetching again"
    rm -rf "${dir}"
  fi
  if [[ ! -x "${dir}/bin/clang" ]]; then
    log "Toolchain ${TOOLCHAIN}: ${TOOLCHAIN_GIT} ${TOOLCHAIN_GIT_BRANCH} / ${TOOLCHAIN_GIT_DIR}"
    rm -rf "${tmp}" "${dir}"
    mkdir -p "$(dirname "${dir}")"
    git clone -n --depth=1 --filter=tree:0 -b "${TOOLCHAIN_GIT_BRANCH}" --single-branch "${TOOLCHAIN_GIT}" "${tmp}"
    git -C "${tmp}" sparse-checkout init --cone
    git -C "${tmp}" sparse-checkout set "${TOOLCHAIN_GIT_DIR}"
    git -C "${tmp}" checkout -q
    [[ -x "${tmp}/${TOOLCHAIN_GIT_DIR}/bin/clang" ]] || die "No bin/clang in ${TOOLCHAIN_GIT_DIR} of ${TOOLCHAIN_GIT} (${TOOLCHAIN_GIT_BRANCH})"
    commit="$(git -C "${tmp}" rev-parse HEAD)"
    mv "${tmp}/${TOOLCHAIN_GIT_DIR}" "${dir}"
    printf '%s\n' "${commit}" > "${dir}/.commit"
    printf '%s\n' "${cache_identity}" > "${dir}/.identity"
    rm -rf "${tmp}"
  fi
  if [[ -s "${dir}/.commit" ]]; then
    tr -d '[:space:]' < "${dir}/.commit" > "${RELEASE}/toolchain-commit.txt"
  else
    log "::warning::Using cached ${TOOLCHAIN} without a recorded git commit"
  fi
  TOOLCHAIN_BIN="${dir}/bin"
  export PATH="${TOOLCHAIN_BIN}:${PATH}"
  "${TOOLCHAIN_BIN}/clang" --version > "${RELEASE}/toolchain-version.txt"
  sed -n '1,2p' "${RELEASE}/toolchain-version.txt"
}

fetch_toolchain() {
  if [[ -n "${TOOLCHAIN_GIT}" ]]; then
    fetch_toolchain_git
    return
  fi
  [[ -n "${TOOLCHAIN_URL}" ]] || die "No download URL for toolchain ${TOOLCHAIN}. See config/toolchains.json"
  local dir="${ROOT}/toolchains/${TOOLCHAIN}"
  local expected="${TOOLCHAIN_SHA256,,}" cached_sha="" cache_identity="" cached_identity=""
  cache_identity="$(printf '%s\n%s\n' "${TOOLCHAIN_URL}" "${expected}" | sha256sum | awk '{print $1}')"
  if [[ -f "${dir}/.archive.sha256" ]]; then
    cached_sha="$(tr -d '[:space:]' < "${dir}/.archive.sha256")"
  fi
  if [[ -f "${dir}/.identity" ]]; then
    cached_identity="$(tr -d '[:space:]' < "${dir}/.identity")"
  fi
  if [[ -x "${dir}/bin/clang" && "${cached_identity}" != "${cache_identity}" ]]; then
    log "Cached ${TOOLCHAIN} was created from a different URL/checksum identity; downloading again"
    rm -rf "${dir}"
  fi
  if [[ ! -x "${dir}/bin/clang" ]]; then
    local archive="${SRC}/toolchain.archive" tmp="${SRC}/toolchain-tmp" actual_sha
    local display_url
    display_url="$(python3 - "${TOOLCHAIN_URL}" <<'PYURL'
import sys, urllib.parse
parsed = urllib.parse.urlsplit(sys.argv[1])
host = parsed.hostname or ""
if parsed.port:
    host += f":{parsed.port}"
print(urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, "", "")))
PYURL
)"
    log "Toolchain ${TOOLCHAIN}: ${display_url}"
    curl -fL --retry 3 --retry-all-errors -o "${archive}" "${TOOLCHAIN_URL}"
    actual_sha="$(sha256sum "${archive}" | awk '{print $1}')"
    if [[ -n "${expected}" && "${actual_sha}" != "${expected}" ]]; then
      rm -f "${archive}"
      die "Toolchain SHA-256 mismatch: expected ${expected}, got ${actual_sha}"
    fi
    printf '%s\n' "${actual_sha}" > "${RELEASE}/toolchain-archive.sha256"
    rm -rf "${tmp}" "${dir}"
    mkdir -p "${tmp}" "$(dirname "${dir}")"
    python3 "${ROOT}/scripts/safe_extract.py" "${archive}" "${tmp}"
    rm -f "${archive}"
    local clang_bin
    clang_bin="$(find "${tmp}" -maxdepth 4 \( -type f -o -type l \) -path '*/bin/clang' -print -quit)"
    [[ -n "${clang_bin}" ]] || die "No bin/clang found in downloaded ${TOOLCHAIN} archive (${display_url})"
    mv "$(dirname "$(dirname "${clang_bin}")")" "${dir}"
    printf '%s\n' "${actual_sha}" > "${dir}/.archive.sha256"
    printf '%s\n' "${cache_identity}" > "${dir}/.identity"
    rm -rf "${tmp}"
  else
    if [[ -n "${cached_sha}" ]]; then
      printf '%s\n' "${cached_sha}" > "${RELEASE}/toolchain-archive.sha256"
    else
      log "::warning::Using cached ${TOOLCHAIN} without recorded archive checksum"
    fi
  fi
  TOOLCHAIN_BIN="${dir}/bin"
  export PATH="${TOOLCHAIN_BIN}:${PATH}"
  "${TOOLCHAIN_BIN}/clang" --version > "${RELEASE}/toolchain-version.txt"
  sed -n '1,2p' "${RELEASE}/toolchain-version.txt"
}

kconfig_path() {
  local candidate
  for candidate in \
    "${KERNEL_DIR}/KernelSU/kernel/Kconfig" \
    "${KERNEL_DIR}/KernelSU-Next/kernel/Kconfig"
  do
    if [[ -f "${candidate}" ]]; then
      printf '%s\n' "${candidate}"
      return 0
    fi
  done
  return 1
}

setup_manager_from() {
  local repo="$1" ref="$2"
  local url="https://raw.githubusercontent.com/${repo}/${ref}/${MANAGER_SETUP}"
  log "Manager setup ${repo} @ ${ref}"
  rm -rf "${KERNEL_DIR}/KernelSU" "${KERNEL_DIR}/KernelSU-Next" \
    "${KERNEL_DIR}/drivers/kernelsu" "${KERNEL_DIR}/common/drivers/kernelsu"
  curl -fsSL --retry 3 --retry-all-errors "${url}" -o "${SRC}/manager-setup.sh"
  if [[ "${MANAGER}" == "sukisu-nova" ]] && grep -qF 'https://git.zako.shirkneko.top:20004/shirkneko/SukiSU' "${SRC}/manager-setup.sh"; then
    sed -i 's#https://git.zako.shirkneko.top:20004/shirkneko/SukiSU#https://github.com/SukiSU-Nova/SukiSU-Nova#g' "${SRC}/manager-setup.sh"
    log "SukiSU Nova setup: replaced legacy clone URL with the official GitHub repository"
  fi
  sha256sum "${SRC}/manager-setup.sh" | awk '{print $1}' > "${RELEASE}/manager-setup.sha256"
  (
    cd "${KERNEL_DIR}"
    bash "${SRC}/manager-setup.sh" "${ref}"
  )
}

apply_patch() {
  local dir="$1" file="$2"
  if [[ ! -f "${file}" ]]; then
    die "Missing patch ${file}"
  fi
  if ( cd "${dir}" && patch -p1 --dry-run --forward < "${file}" >/dev/null ); then
    ( cd "${dir}" && patch -p1 --forward < "${file}" )
    return 0
  fi
  if ( cd "${dir}" && patch -p1 --dry-run --forward --fuzz=3 < "${file}" >/dev/null ); then
    log "::warning::Applied $(basename "${file}") with fuzz 3"
    ( cd "${dir}" && patch -p1 --forward --fuzz=3 < "${file}" )
    return 0
  fi
  # Say which files and hunks missed, so the log shows the reason and not only the failure.
  log "::group::Why $(basename "${file}") does not apply in ${dir##*/}"
  ( cd "${dir}" && patch -p1 --dry-run --forward --fuzz=3 < "${file}" 2>&1 || true ) \
    | awk '/^(patching|checking) file /{f=$3} /FAILED|can.t find file|Reversed|out of [0-9]+ hunk/ { if (f != last) { print f; last = f } print "  " $0 }' \
    | head -n 40
  log "::endgroup::"
  return 1
}

apply_manager() {
  if [[ "${MANAGER}" == "none" ]]; then
    log "No root manager"
    return
  fi
  setup_manager_from "${MANAGER_REPO}" "${MANAGER_REF}"
  kconfig_path >/dev/null || die "Manager setup did not create a kernel Kconfig"
}

record_manager_commit() {
  local candidate
  : > "${RELEASE}/manager-commit.txt"
  if [[ "${MANAGER}" == "none" ]]; then
    printf 'n/a\n' > "${RELEASE}/manager-commit.txt"
    return 0
  fi
  for candidate in "${KERNEL_DIR}/KernelSU" "${KERNEL_DIR}/KernelSU-Next"; do
    if git -C "${candidate}" rev-parse HEAD >/dev/null 2>&1; then
      git -C "${candidate}" rev-parse HEAD > "${RELEASE}/manager-commit.txt"
      return 0
    fi
  done
  printf 'unknown\n' > "${RELEASE}/manager-commit.txt"
  if [[ "${MANAGER}" != "none" ]]; then
    log "::warning::Could not determine the installed manager commit"
  fi
}

# The manager prints "-- <name> version: <number>" while the kernel builds (for example KernelSU-Next version: 33757).
# Keep that number for the notification; an empty file means it was not found.
record_manager_version() {
  local log_file="${KERNEL_DIR}/out/make-output.log" version=""
  if [[ -f "${log_file}" ]]; then
    version="$(grep -m1 -E '^-- .*SU[^:]* version: [0-9]+ *$' "${log_file}" 2>/dev/null | sed -E 's/.* version: ([0-9]+) *$/\1/' || true)"
  fi
  printf '%s\n' "${version}" > "${RELEASE}/manager-version.txt"
}

apply_susfs() {
  if [[ "${ENABLE_SUSFS}" != "true" ]]; then
    log "SUSFS disabled"
    return
  fi
  [[ "${MANAGER}" != "none" ]] || die "SUSFS needs a root manager"
  local susfs_dir="${SRC}/susfs4ksu"
  rm -rf "${susfs_dir}"
  git init -q "${susfs_dir}"
  git -C "${susfs_dir}" remote add origin "${SUSFS_REPO}"
  git_fetch_retry "${susfs_dir}" 1 "${SUSFS_BRANCH}" || die "Unable to fetch SUSFS branch ${SUSFS_BRANCH}"
  if [[ -n "${SUSFS_REF}" ]]; then
    git_fetch_retry "${susfs_dir}" 1 "${SUSFS_REF}" || die "Unable to fetch SUSFS ref ${SUSFS_REF}"
  fi
  git -C "${susfs_dir}" checkout -q --detach FETCH_HEAD
  git -C "${susfs_dir}" rev-parse HEAD > "${RELEASE}/susfs-commit.txt"
  log "SUSFS $(cat "${RELEASE}/susfs-commit.txt") from ${SUSFS_BRANCH}"

  local kconfig manager_root
  kconfig="$(kconfig_path)" || die "SUSFS needs the manager Kconfig"
  manager_root="$(dirname "$(dirname "${kconfig}")")"
  if ! grep -q '^config KSU_SUSFS$' "${kconfig}"; then
    local hook="${susfs_dir}/kernel_patches/KernelSU/10_enable_susfs_for_ksu.patch"
    apply_patch "${manager_root}" "${hook}" \
      || die "SUSFS manager patch does not apply on ${MANAGER_REPO}@${MANAGER_REF}. See the hunks above. A fork that changed the same files cannot take the official patch, and pinning an older fork commit will not help; use another manager or enable_susfs=false."
  else
    log "Manager already has KSU_SUSFS; skipping 10_enable_susfs_for_ksu.patch"
  fi

  local kernel_patch="${susfs_dir}/kernel_patches/50_add_susfs_in_gki-${SUSFS_BRANCH#gki-}.patch"
  if grep -q 'susfs\.o' "${KERNEL_DIR}/fs/Makefile"; then
    log "Kernel already references susfs.o; skipping the kernel SUSFS patch"
  else
    if [[ -f "${ROOT}/scripts/apply_susfs_compat.py" && -f "${kernel_patch}" ]]; then
      python3 "${ROOT}/scripts/apply_susfs_compat.py" \
        --kernel-dir "${KERNEL_DIR}" \
        --patch "${kernel_patch}" || true
    fi
    apply_patch "${KERNEL_DIR}" "${kernel_patch}" \
      || die "SUSFS kernel patch failed for ${SUSFS_BRANCH}. Check ${kernel_patch}"
  fi
  cp -a "${susfs_dir}/kernel_patches/fs/." "${KERNEL_DIR}/fs/"
  cp -a "${susfs_dir}/kernel_patches/include/linux/." "${KERNEL_DIR}/include/linux/"
  if [[ -f "${susfs_dir}/kernel_patches/include/linux/susfs.h" ]]; then
    grep -m1 'SUSFS_VERSION' "${susfs_dir}/kernel_patches/include/linux/susfs.h" | tee "${RELEASE}/susfs-version.txt" || true
  fi
}

apply_nomount() {
  if [[ "${BUILTIN_NOMOUNT}" == "true" ]]; then
    log "NoMount is built into ${KERNEL_SOURCE}: skipping the external NoMount setup"
    return
  fi
  if [[ "${ENABLE_NOMOUNT}" != "true" ]]; then
    log "NoMount disabled"
    return
  fi
  local repo_base="${NOMOUNT_REPO%.git}"
  repo_base="${repo_base%/}"
  local raw
  if [[ "${repo_base}" == https://github.com/* ]]; then
    local slug="${repo_base#https://github.com/}"
    raw="https://raw.githubusercontent.com/${slug}/${NOMOUNT_REF}/kernel/setup.sh"
  else
    raw="${repo_base}/raw/${NOMOUNT_REF}/kernel/setup.sh"
  fi
  log "NoMount setup @ ${NOMOUNT_REF}"
  curl -fsSL --retry 3 --retry-all-errors "${raw}" -o "${SRC}/nomount-setup.sh"
  sha256sum "${SRC}/nomount-setup.sh" | awk '{print $1}' > "${RELEASE}/nomount-setup.sha256"
  (
    cd "${KERNEL_DIR}"
    bash "${SRC}/nomount-setup.sh" "${NOMOUNT_REF}"
  )
  [[ -e "${KERNEL_DIR}/fs/nomount/Kconfig" || -L "${KERNEL_DIR}/fs/nomount" ]] || die "NoMount setup did not link fs/nomount"
  # Record the ref and, when fs/nomount comes from its own git checkout, the commit, for the notification.
  # The kernel tree's own commit must never be taken for NoMount's, so the checkout has to be a different repo.
  local nomount_sha="" nomount_dir nomount_top
  nomount_dir="$(readlink -f "${KERNEL_DIR}/fs/nomount" 2>/dev/null || true)"
  if [[ -n "${nomount_dir}" ]]; then
    nomount_top="$(git -C "${nomount_dir}" rev-parse --show-toplevel 2>/dev/null || true)"
    if [[ -n "${nomount_top}" && "$(readlink -f "${nomount_top}")" != "$(readlink -f "${KERNEL_DIR}")" ]]; then
      nomount_sha="$(git -C "${nomount_dir}" rev-parse HEAD 2>/dev/null || true)"
    fi
  fi
  printf '%s %s\n' "${NOMOUNT_REF}" "${nomount_sha}" > "${RELEASE}/nomount-version.txt"
}

apply_droidspaces() {
  if [[ "${ENABLE_DROIDSPACES}" != "true" ]]; then
    return
  fi
  log "Applying Droidspaces GKI kABI patches"
  python3 "${ROOT}/scripts/apply_droidspaces.py" \
    --kernel-dir "${KERNEL_DIR}" \
    --record "${RELEASE}/droidspaces-version.txt"
}

apply_custom_patches() {
  if [[ ! -d "${ROOT}/patches" || -z "${SOURCE_KEY:-}" ]]; then
    return
  fi
  python3 "${ROOT}/scripts/apply_custom_patches.py" \
    --kernel-dir "${KERNEL_DIR}" \
    --patches-dir "${ROOT}/patches" \
    --source "${SOURCE_KEY}" \
    --record "${RELEASE}/custom-patches.txt"
}

setlocalversion_uses_scmversion() {
  [[ -f "${KERNEL_DIR}/scripts/setlocalversion" ]] && grep -q '\.scmversion' "${KERNEL_DIR}/scripts/setlocalversion"
}

gki_kleaf_prefix() {
  local cfg_common="${KERNEL_DIR}/build.config.common"
  [[ -f "${cfg_common}" ]] || return 0
  local branch="" kmi_gen="" android_rel=""
  branch="$(sed -n 's/^[[:space:]]*BRANCH=\([^#[:space:]]*\).*$/\1/p' "${cfg_common}" | tail -n 1 | tr -d "\"'")"
  kmi_gen="$(sed -n 's/^[[:space:]]*KMI_GENERATION=\([^#[:space:]]*\).*$/\1/p' "${cfg_common}" | tail -n 1 | tr -d "\"'")"
  if [[ "${branch}" =~ ^(android[0-9]+)- ]]; then
    android_rel="${BASH_REMATCH[1]}"
    if [[ "${kmi_gen}" =~ ^[0-9]+$ ]]; then
      printf -- '-%s-%s' "${android_rel}" "${kmi_gen}"
    fi
  fi
}

configure_uname_suffix() {
  local out="$1" aospa_suffix="$2"
  local cfg=(scripts/config --file "${out}/.config")
  local scm="" gki_prefix="" page_suffix="" trailing_dirty=""
  local use_scmversion="false"
  if setlocalversion_uses_scmversion; then
    use_scmversion="true"
  fi

  if [[ "${use_scmversion}" == "false" && -z "${KERNEL_NAME:-}" && -z "${aospa_suffix}" ]]; then
    gki_prefix="$(gki_kleaf_prefix)"
    local current_lv=""
    current_lv="$(sed -n 's/^CONFIG_LOCALVERSION="\(.*\)"$/\1/p; s/^CONFIG_LOCALVERSION=\([^"].*\)$/\1/p' "${out}/.config" | tail -n 1)"
    if [[ "${current_lv}" =~ ^-(4|16)k$ ]]; then
      page_suffix="${current_lv}"
      ( cd "${KERNEL_DIR}" && "${cfg[@]}" --set-str LOCALVERSION "" ) || true
    fi
  fi

  if [[ -n "${aospa_suffix}" ]]; then
    scm="${aospa_suffix}"
  elif [[ "${UNAME_HASH}" == "true" || "${UNAME_RUN_ID}" != "off" ]]; then
    if [[ "${UNAME_HASH}" == "true" ]]; then
      local sha
      if sha="$(git -C "${KERNEL_DIR}" rev-parse --short=12 HEAD 2>/dev/null)"; then
        scm+="-g${sha}"
      fi
    fi
    case "${UNAME_RUN_ID}" in
      off) ;;
      auto)
        # Android GKI 6.3+ (Kleaf, e.g. Evolution X 6.6) uses -android15-8-g<sha>-4k
        # without an -ab<run_id> suffix by default; 5.10 trees keep -ab<run_id>.
        if [[ -z "${gki_prefix}" ]]; then
          scm+="-ab${GITHUB_RUN_ID:-0}"
        fi
        ;;
      ab)
        scm+="-ab${GITHUB_RUN_ID:-0}"
        ;;
      dirty)
        trailing_dirty="-dirty"
        ;;
      run)
        scm+="-r${GITHUB_RUN_NUMBER:-0}"
        ;;
      date)
        local run_date="${BUILD_DATE:-}"
        [[ -n "${run_date}" ]] || run_date="$(date +%Y%m%d)"
        scm+="-${run_date}"
        ;;
      *) scm+="-${UNAME_RUN_ID}" ;;
    esac
  fi

  if [[ "${use_scmversion}" == "true" ]]; then
    # Linux <= 6.2 reads .scmversion inside scm_version() when LOCALVERSION_AUTO=y.
    scm="${scm}${trailing_dirty}"
    if [[ -n "${scm}" ]]; then
      ( cd "${KERNEL_DIR}" && "${cfg[@]}" -e LOCALVERSION_AUTO ) || true
    fi
    printf '%s' "${scm}" > "${KERNEL_DIR}/.scmversion"
    printf '%s' "${scm}" > "${out}/.scmversion"
    UNAME_LOCALVERSION_SET="false"
  else
    # Linux 6.3+ (e.g. 6.6) dropped .scmversion support in scripts/setlocalversion.
    # Disable LOCALVERSION_AUTO so git hash/-dirty detection never runs, and pass
    # LOCALVERSION="${scm}" to make (which suppresses "+" even when scm is empty).
    # For Android GKI trees, assemble <gki_prefix><scm><page_suffix><trailing_dirty>
    # so -android15-8 comes first, -4k/-16k stays at the end, and -dirty trails last.
    scm="${gki_prefix}${scm}${page_suffix}${trailing_dirty}"
    ( cd "${KERNEL_DIR}" && "${cfg[@]}" -d LOCALVERSION_AUTO ) || true
    rm -f "${KERNEL_DIR}/.scmversion" "${out}/.scmversion"
    UNAME_LOCALVERSION_SET="true"
  fi
  UNAME_SCM_SUFFIX="${scm}"
  log "uname suffix: ${scm:-none}"
}

# Under Clang Full LTO (-flto without -fsplit-lto-unit) with KCFI enabled
# (CONFIG_CFI_CLANG=y, e.g. Evolution-X Linux 6.6), cpu_replace_ttbr1() is
# static inline in arch/arm64/include/asm/mmu_context.h, so multiple built-in
# translation units (mmu.c, cpufeature.c, suspend.c) each emit
# `.weak __kcfi_typeid_idmap_cpu_replace_ttbr1` via module inline asm. When
# Full LTO merges those bitcode modules into ld-temp.o, `.lto_discard` on the
# non-prevailing copies can leave __kcfi_typeid_idmap_cpu_replace_ttbr1
# unresolved for arch/arm64/mm/proc.S (.idmap.text). Moving cpu_replace_ttbr1()
# out-of-line into arch/arm64/mm/mmu.c (matching mainline Linux) guarantees a
# single emitting TU with zero KCFI downgrade and auto-skips if already fixed.
apply_kcfi_full_lto_fixup() {
  local out="$1"
  local root_dir
  root_dir="${ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
  python3 "${root_dir}/scripts/apply_kcfi_full_lto.py" \
    --kernel-dir "${KERNEL_DIR}" \
    --config-file "${out}/.config" \
    --lto "${LTO}"
}

make_kernel() {
  unset LOCALVERSION
  export ARCH
  export SUBARCH="${ARCH}"
  export KBUILD_BUILD_USER KBUILD_BUILD_HOST
  export PATH="${TOOLCHAIN_BIN}:${PATH}"
  local cc="clang"
  if [[ "${USE_CCACHE}" == "true" ]] && command -v ccache >/dev/null 2>&1; then
    export CCACHE_DIR="${CCACHE_DIR:-${HOME}/.ccache}"
    export CCACHE_BASEDIR="${KERNEL_DIR}"
    export CCACHE_COMPILERCHECK=content
    export CCACHE_NOHASHDIR=true
    export CCACHE_SLOPPINESS="file_macro,time_macros,include_file_mtime,include_file_ctime"
    export CCACHE_COMPRESS=true
    ccache -M "${CCACHE_MAXSIZE:-4G}" >/dev/null
    ccache -o compression=true || true
    ccache -o compression_level=6 || true
    if [[ ! -f "${SRC}/.ccache-zeroed" ]]; then
      ccache -z || true
      : > "${SRC}/.ccache-zeroed"
    fi
    cc="ccache clang"
  fi

  local jobs
  jobs="${JOBS:-$(nproc --all)}"
  if [[ -z "${JOBS_FORCE:-}" && -n "${TOOLCHAIN_MAX_JOBS}" && "${jobs}" -gt "${TOOLCHAIN_MAX_JOBS}" ]]; then
    log "Capping jobs from ${jobs} to ${TOOLCHAIN_MAX_JOBS} for ${TOOLCHAIN}"
    jobs="${TOOLCHAIN_MAX_JOBS}"
  fi

  local out="${KERNEL_DIR}/out"
  mkdir -p "${out}"
  local common=(O="${out}" ARCH="${ARCH}" LLVM=1 LLVM_IAS=1 CC="${cc}")

  case "${DEFCONFIG_MODE}" in
    single)
      [[ -n "${DEFCONFIG_SINGLE}" ]] || die "single defconfig mode needs a defconfig name"
      log "defconfig ${DEFCONFIG_SINGLE}"
      make -C "${KERNEL_DIR}" "${common[@]}" "${DEFCONFIG_SINGLE}"
      ;;
    gki_fragments)
      log "defconfig gki_defconfig + fragments"
      make -C "${KERNEL_DIR}" "${common[@]}" gki_defconfig
      local fragment paths=()
      for fragment in ${GKI_FRAGMENTS}; do
        local path="${KERNEL_DIR}/arch/${ARCH}/configs/${fragment}"
        [[ -f "${path}" ]] || die "Missing fragment ${path}"
        paths+=("${path}")
        log "  + ${fragment}"
      done
      "${KERNEL_DIR}/scripts/kconfig/merge_config.sh" -O "${out}" -m "${out}/.config" "${paths[@]}"
      ;;
    *)
      die "Bad DEFCONFIG_MODE ${DEFCONFIG_MODE}"
      ;;
  esac

  # AOSPA uname style: the name comes from the source branch unless kernel_name is set, and the suffix replaces
  # the -g<hash> and -ab<run id> parts. It needs the three manifest checkouts, so other sources fall back.
  local aospa_suffix=""
  if [[ "${USE_UNAME_STYLE}" == "aospa" ]]; then
    aospa_suffix="$(aospa_uname_suffix)"
    if [[ -n "${aospa_suffix}" ]]; then
      [[ -n "${KERNEL_NAME}" ]] || KERNEL_NAME="$(aospa_kernel_name)"
    else
      log "::warning::AOSPA uname style needs the kernel, sm8450-modules and sm8450-devicetrees checkouts of a manifest source; using the normal uname suffix"
    fi
  fi
  local cfg=(scripts/config --file "${out}/.config")
  if [[ -n "${KERNEL_NAME}" ]]; then
    local localver="${KERNEL_NAME}"
    [[ "${localver}" == -* ]] || localver="-${localver}"
    ( cd "${KERNEL_DIR}" && "${cfg[@]}" --set-str LOCALVERSION "${localver}" ) || true
    log "Kernel localversion: ${localver} (${KBUILD_BUILD_USER}@${KBUILD_BUILD_HOST})"
  fi
  local UNAME_SCM_SUFFIX="" UNAME_LOCALVERSION_SET="false"
  configure_uname_suffix "${out}" "${aospa_suffix}"
  if [[ "${UNAME_LOCALVERSION_SET}" == "true" ]]; then
    common+=(LOCALVERSION="${UNAME_SCM_SUFFIX}")
  fi
  if [[ "${MANAGER}" != "none" ]]; then
    ( cd "${KERNEL_DIR}" && "${cfg[@]}" -e KSU )
  else
    # Manager Kconfig can be present without a manager (image-menu bootstraps it for the stock variant).
    # If that Kconfig enables KSU by default, olddefconfig switches it on by itself and drivers/kernelsu
    # is compiled into the stock Image (seen in CI). Write the choice down explicitly.
    ( cd "${KERNEL_DIR}" && "${cfg[@]}" -d KSU ) || true
  fi
  if [[ "${ENABLE_SUSFS}" == "true" ]]; then
    ( cd "${KERNEL_DIR}" && "${cfg[@]}" -e KSU_SUSFS )
  else
    # Managers that carry KSU_SUSFS themselves (KernelSU-Next, SukiSU Nova, BakaSU) must not turn it on
    # when SUSFS was not requested: the kernel-side SUSFS code is not in that tree.
    ( cd "${KERNEL_DIR}" && "${cfg[@]}" -d KSU_SUSFS ) || true
  fi
  if [[ "${BUILTIN_NOMOUNT}" == "true" ]]; then
    log "NoMount: keeping the source's own CONFIG_NOMOUNT setting"
  elif [[ "${ENABLE_NOMOUNT}" == "true" ]]; then
    ( cd "${KERNEL_DIR}" && "${cfg[@]}" -e NOMOUNT )
  else
    ( cd "${KERNEL_DIR}" && "${cfg[@]}" -d NOMOUNT ) || true
  fi

  if [[ "${ENABLE_DROIDSPACES}" == "true" ]]; then
    python3 "${ROOT}/scripts/apply_droidspaces.py" \
      --kernel-dir "${KERNEL_DIR}" \
      --config-file "${out}/.config"
  fi
  case "${LTO}" in
    none)
      ( cd "${KERNEL_DIR}" && "${cfg[@]}" -d LTO_CLANG -d LTO_CLANG_THIN -d LTO_CLANG_FULL -e LTO_NONE ) || true
      ( cd "${KERNEL_DIR}" && "${cfg[@]}" -e LTO_CLANG_NONE ) || true
      ;;
    thin)
      ( cd "${KERNEL_DIR}" && "${cfg[@]}" -d LTO_NONE -d LTO_CLANG_NONE -d LTO_CLANG_FULL -e LTO_CLANG -e LTO_CLANG_THIN ) || true
      ;;
    full)
      ( cd "${KERNEL_DIR}" && "${cfg[@]}" -d LTO_NONE -d LTO_CLANG_NONE -d LTO_CLANG_THIN -e LTO_CLANG -e LTO_CLANG_FULL ) || true
      ;;
  esac

  if [[ -n "${EXTRA_KCONFIG:-}" ]]; then
    python3 "${ROOT}/scripts/apply_extra_kconfig.py" \
      --kernel-dir "${KERNEL_DIR}" \
      --config-file "${out}/.config" \
      --spec "${EXTRA_KCONFIG}"
  fi
  make -C "${KERNEL_DIR}" "${common[@]}" olddefconfig
  if [[ -n "${EXTRA_KCONFIG:-}" ]]; then
    python3 "${ROOT}/scripts/apply_extra_kconfig.py" \
      --verify \
      --config-file "${out}/.config" \
      --spec "${EXTRA_KCONFIG}" \
      --record "${RELEASE}/extra-kconfig-status.txt"
  fi
  if [[ "${MANAGER}" != "none" ]] && ! grep -Eq '^(CONFIG_KSU=y|CONFIG_KSU=m)$' "${out}/.config"; then
    die "CONFIG_KSU did not stay enabled"
  fi
  if [[ "${MANAGER}" == "none" ]] && grep -Eq '^(CONFIG_KSU=y|CONFIG_KSU=m)$' "${out}/.config"; then
    die "CONFIG_KSU is enabled in a build without a manager; the stock Image would contain KernelSU"
  fi
  if [[ "${ENABLE_SUSFS}" == "true" ]] && ! grep -q '^CONFIG_KSU_SUSFS=y$' "${out}/.config"; then
    die "CONFIG_KSU_SUSFS did not stay enabled"
  fi
  if [[ "${ENABLE_NOMOUNT}" == "true" ]] && ! grep -q '^CONFIG_NOMOUNT=y$' "${out}/.config"; then
    die "CONFIG_NOMOUNT=y did not stay enabled"
  fi
  if [[ "${ENABLE_DROIDSPACES}" == "true" ]]; then
    local ds_opt
    for ds_opt in CONFIG_SYSVIPC CONFIG_POSIX_MQUEUE CONFIG_IPC_NS CONFIG_PID_NS CONFIG_DEVTMPFS; do
      grep -q "^${ds_opt}=y$" "${out}/.config" || die "Droidspaces required option ${ds_opt}=y did not stay enabled"
    done
  fi
  apply_kcfi_full_lto_fixup "${out}"

  if [[ "${CONFIG_ONLY:-0}" == "1" ]]; then
    python3 "${ROOT}/scripts/audit_kernel.py" \
      --config-file "${out}/.config" \
      --output "${RELEASE}/kernel-audit.json"
    log "Dry-run config-check passed (${DEFCONFIG_MODE}; kernel compilation skipped)"
    return 0
  fi

  if [[ "${LTO}" == "thin" ]]; then
    local default_lto_jobs mem_gib=0
    default_lto_jobs="$(nproc --all)"
    if [[ -r /proc/meminfo ]]; then
      mem_gib="$(awk '/^MemTotal:/ {printf "%d", $2 / 1048576}' /proc/meminfo 2>/dev/null || echo 0)"
    fi
    if (( mem_gib > 0 && mem_gib <= 18 )); then
      (( default_lto_jobs > 2 )) && default_lto_jobs=2
    else
      (( default_lto_jobs > 4 )) && default_lto_jobs=4
    fi
    local wrapper="${SRC}/ld-thinlto-wrapper" jobs_lto="${THINLTO_JOBS:-${default_lto_jobs}}"
    local cache="${HOME}/.cache/thinlto"
    mkdir -p "${cache}"
    cat > "${wrapper}" <<EOF
#!/bin/bash
exec ld.lld "\$@" --thinlto-jobs=${jobs_lto} --thinlto-cache-dir=${cache}
EOF
    chmod +x "${wrapper}"
    export LD="${wrapper}" HOSTLD="${wrapper}"
    log "ThinLTO jobs=${jobs_lto} (host RAM ~${mem_gib} GiB)"
  fi

  local targets=(Image)
  if [[ "${BUILD_SCOPE}" == "full" ]]; then
    targets+=(modules dtbs)
  fi
  # Run the compiler/linker at lower CPU/I/O priority and higher oom_score_adj so
  # the GitHub Actions runner agent stays responsive and is never the OOM victim.
  local -a make_prefix=()
  command -v ionice >/dev/null 2>&1 && make_prefix+=(ionice -c 2 -n 7)
  command -v nice >/dev/null 2>&1 && make_prefix+=(nice -n 5)
  # The output is also kept in out/make-output.log: the manager prints its version there.
  (
    echo 500 > /proc/self/oom_score_adj 2>/dev/null || true
    exec "${make_prefix[@]}" make -C "${KERNEL_DIR}" -j"${jobs}" "${common[@]}" "${targets[@]}"
  ) 2>&1 | tee "${out}/make-output.log"

  local image=""
  for candidate in Image Image.gz Image.gz-dtb; do
    if [[ -s "${out}/arch/${ARCH}/boot/${candidate}" ]]; then
      image="${out}/arch/${ARCH}/boot/${candidate}"
      break
    fi
  done
  [[ -n "${image}" ]] || die "No Image under ${out}/arch/${ARCH}/boot"
  local bytes
  bytes="$(stat -c%s "${image}")"
  [[ "${bytes}" -gt 2000000 ]] || die "Image is unexpectedly small (${bytes} bytes)"
  cp -f "${image}" "${RELEASE}/$(basename "${image}")"
  log "Image ${bytes} bytes"

  # Record the kernel version string for the Actions summary. The binary holds the format
  # string "Linux version %s (%s)" first, so only match a banner that starts with a digit.
  gzip -cdf "${image}" 2>/dev/null | grep -a -m1 -o 'Linux version [0-9][[:print:]]*' > "${RELEASE}/proc-version.txt" || true
  awk 'NR==1 {print $3}' "${RELEASE}/proc-version.txt" > "${RELEASE}/kernel-release.txt"
  if [[ ! -s "${RELEASE}/kernel-release.txt" ]]; then
    cat "${out}/include/config/kernel.release" > "${RELEASE}/kernel-release.txt" 2>/dev/null || true
  fi
  log "Kernel release: $(cat "${RELEASE}/kernel-release.txt")"

  if [[ "${BUILD_SCOPE}" == "full" ]]; then
    build_techpack "${cc}" "${jobs}" "${out}"

    local ko_roots=("${out}")
    if [[ -n "${MODULES_SRC}" && -d "${KERNEL_DIR}/${MODULES_SRC}" ]]; then
      ko_roots+=("${KERNEL_DIR}/${MODULES_SRC}")
    fi
    if find "${ko_roots[@]}" -name '*.ko' -print -quit | grep -q .; then
      find "${ko_roots[@]}" -name '*.ko' -print0 | tar --null -T - -czf "${RELEASE}/modules.tar.gz"
    fi
    if find "${out}/arch/${ARCH}/boot/dts" -name '*.dtb' -print -quit 2>/dev/null | grep -q .; then
      find "${out}/arch/${ARCH}/boot/dts" -name '*.dtb' -print0 | tar --null -T - -czf "${RELEASE}/dtbs.tar.gz"
    fi
  fi

  if [[ "${USE_CCACHE}" == "true" ]] && command -v ccache >/dev/null 2>&1; then
    ccache -s > "${RELEASE}/ccache-stats.txt" || true
  fi

  local -a audit_args=(
    --config-file "${out}/.config"
    --image "${RELEASE}/${image##*/}"
    --output "${RELEASE}/kernel-audit.json"
  )
  [[ -f "${RELEASE}/modules.tar.gz" ]] && audit_args+=(--modules-tar "${RELEASE}/modules.tar.gz")
  [[ -f "${RELEASE}/dtbs.tar.gz" ]] && audit_args+=(--dtbs-tar "${RELEASE}/dtbs.tar.gz")
  python3 "${ROOT}/scripts/audit_kernel.py" "${audit_args[@]}" || true
}

build_techpack() {
  local cc="$1" jobs="$2" out="$3"
  if [[ -z "${MODULES_SRC}" || -z "${MODULES_LIST}" || ! -f "${ROOT}/${MODULES_LIST}" ]]; then
    log "No techpack list for this source"
    return
  fi
  local src="${KERNEL_DIR}/${MODULES_SRC}"
  if [[ ! -d "${src}" ]]; then
    die "Techpack directory missing: ${src}"
  fi
  local module skipped="${RELEASE}/skipped-techpack.txt"
  : > "${skipped}"
  while IFS= read -r module; do
    [[ -z "${module}" || "${module}" == \#* ]] && continue
    if [[ ! -d "${src}/${module}" ]]; then
      log "::warning::Skipping missing techpack ${module}"
      printf '%s\n' "${module}" >> "${skipped}"
      continue
    fi
    log "Techpack ${module}"
    run_techpack_module "${KERNEL_DIR}" "${src}/${module}" "${jobs}" "${out}" "${ARCH}" "${cc}"
  done < "${ROOT}/${MODULES_LIST}"
  if [[ ! -s "${skipped}" ]]; then
    rm -f "${skipped}"
  else
    log "::warning::$(wc -l < "${skipped}" | tr -d ' ') configured techpack module(s) were not present; see skipped-techpack.txt"
  fi
}

record_build_stats() {
  local -a stats_args=(--output "${RELEASE}/build-stats.json")
  if [[ -n "${BUILD_START_EPOCH:-}" && "${BUILD_START_EPOCH}" =~ ^[0-9]+$ ]]; then
    stats_args+=(--start-epoch "${BUILD_START_EPOCH}")
  fi
  if [[ "${USE_CCACHE}" == "true" ]]; then
    stats_args+=(--run-ccache)
  fi
  python3 "${ROOT}/scripts/record_build_stats.py" "${stats_args[@]}" || true
}

write_build_metadata() {
  local zip_name="$1" menu_variants="${2:-}"
  record_build_stats
  local -a extra_args=()
  [[ -n "${GITHUB_STEP_SUMMARY:-}" ]] && extra_args+=(--step-summary "${GITHUB_STEP_SUMMARY}")
  [[ -n "${menu_variants}" ]] && extra_args+=(--menu-variants "${menu_variants}")
  python3 "${ROOT}/scripts/write_metadata.py" --release-dir "${RELEASE}" --zip-name "${zip_name}" "${extra_args[@]}"
}

# Check a finished ZIP before it is hashed and published: it has to pass unzip's own test and hold what AnyKernel3
# needs. For a menu ZIP ("menu") it also checks that every diff listed in bs_patches/managers.txt is inside.
audit_zip() {
  local zip_path="$1" kind="${2:-plain}" listing entry key sha_s
  [[ -s "${zip_path}" ]] || die "ZIP is missing or empty: ${zip_path}"
  unzip -tq "${zip_path}" > /dev/null || die "ZIP failed unzip -t: ${zip_path}"
  listing="$(unzip -Z1 "${zip_path}")"
  for entry in anykernel.sh META-INF/com/google/android/update-binary META-INF/com/google/android/updater-script \
    tools/ak3-core.sh tools/busybox tools/magiskboot; do
    grep -Fxq "${entry}" <<< "${listing}" || die "ZIP is missing ${entry}"
  done
  grep -Eq '^Image(\.gz(-dtb)?)?$' <<< "${listing}" || die "ZIP has no kernel image"
  if [[ "${kind}" == "menu" ]]; then
    for entry in bs_patches/managers.txt bs_patches/sha1.env tools/hpatchz tools/keycheck; do
      grep -Fxq "${entry}" <<< "${listing}" || die "Menu ZIP is missing ${entry}"
    done
    while IFS=';' read -r key _ _ sha_s; do
      [[ -n "${key}" ]] || continue
      grep -Fxq "bs_patches/${key}.p" <<< "${listing}" || die "Menu ZIP is missing bs_patches/${key}.p"
      if [[ -n "${sha_s}" && "${sha_s}" != "-" ]]; then
        grep -Fxq "bs_patches/${key}-susfs.p" <<< "${listing}" || die "Menu ZIP is missing bs_patches/${key}-susfs.p"
      fi
    done < <(unzip -p "${zip_path}" bs_patches/managers.txt)
  fi
  log "ZIP audit passed: $(basename "${zip_path}")"
}

package_boot_img() {
  local kernel_img="$1" out_name="$2"
  [[ "${BUILD_BOOT_IMG:-false}" == "true" ]] || return 0
  [[ -s "${kernel_img}" ]] || die "Cannot build boot.img: missing kernel image ${kernel_img}"
  local -a boot_args=(
    --kernel "${kernel_img}"
    --output "${RELEASE}/${out_name}"
    --write-sha256
  )
  [[ -n "${BOOT_OS_VERSION:-}" ]] && boot_args+=(--os-version "${BOOT_OS_VERSION}")
  [[ -n "${BOOT_OS_PATCH_LEVEL:-}" ]] && boot_args+=(--os-patch-level "${BOOT_OS_PATCH_LEVEL}")
  python3 "${ROOT}/scripts/make_boot_img.py" "${boot_args[@]}"
  log "Packaged GKI v4 boot image: ${out_name}"
}

package_zip() {
  local ak="${ROOT}/ak3-work"
  rm -rf "${ak}"
  clone_ref "${ANYKERNEL_REPO}" "${ak}" "${ANYKERNEL_REF}"
  git -C "${ak}" rev-parse HEAD > "${RELEASE}/anykernel-commit.txt"
  local susfs_tag="nosusfs" nm_tag="nm-off"
  [[ "${ENABLE_NOMOUNT}" == "true" ]] && nm_tag="nm-on"
  [[ "${ENABLE_SUSFS}" == "true" ]] && susfs_tag="susfs"
  local version
  version="$(tr -d '\n' < "${RELEASE}/susfs-version.txt" 2>/dev/null || true)"
  local string="${DEVICE} ${SOURCE_DISPLAY}"
  [[ -n "${KERNEL_NAME}" ]] && string="${string} (${KERNEL_NAME#-})"
  string="${string} ${MANAGER_DISPLAY} ${susfs_tag} ${nm_tag}"
  [[ "${ENABLE_DROIDSPACES}" == "true" ]] && string="${string} droidspaces"
  [[ -n "${version}" ]] && string="${string} ${version}"
  AK_KERNEL_STRING="${string}" AK_DEVICE_NAME_1="${DEVICE_NAME_1}" AK_DEVICE_NAME_2="${DEVICE_NAME_2}" \
    python3 "${ROOT}/scripts/render_ak3.py" "${ROOT}/ak3/anykernel.sh" "${ak}/anykernel.sh"
  if [[ -z "${DEVICE_NAME_2}" ]]; then
    sed -i '/^device.name2=/d' "${ak}/anykernel.sh"
  fi
  local image
  image=""
  for candidate in Image Image.gz Image.gz-dtb; do
    if [[ -s "${RELEASE}/${candidate}" ]]; then
      image="${RELEASE}/${candidate}"
      break
    fi
  done
  [[ -n "${image}" ]] || die "No packaged kernel image found in ${RELEASE}"
  cp -f "${image}" "${ak}/"
  rm -rf "${ak}/.git" "${ak}/README.md" "${ak}/"*.placeholder
  local name="${DEVICE}-${SOURCE_KEY}-${MANAGER}-${BUILD_DATE}.zip"
  (
    cd "${ak}"
    zip -r9 "${RELEASE}/${name}" . -x '.git/*'
  )
  audit_zip "${RELEASE}/${name}"
  ( cd "${RELEASE}" && sha256sum "${name}" > "${name}.sha256" )
  package_boot_img "${image}" "boot-${name%.zip}.img"
  write_build_metadata "${name}"
  log "Packaged ${name}"
}

build_hdiffz() {
  # hdiffz writes the diffs; hpatchz on the host checks that they apply.
  local dir="${SRC}/HDiffPatch"
  local url="https://github.com/sisong/HDiffPatch/releases/download/${HDIFFPATCH_VERSION}/hdiffpatch_${HDIFFPATCH_VERSION}_bin_linux64.zip"
  [[ "$(uname -m)" == "x86_64" ]] || die "The HDiffPatch release binaries are for x86_64, not $(uname -m)"
  mkdir -p "${dir}"
  log "Downloading HDiffPatch ${HDIFFPATCH_VERSION}"
  curl -fL --retry 3 --retry-all-errors -o "${dir}/hdiffpatch.zip" "${url}"
  {
    echo "version=${HDIFFPATCH_VERSION}"
    echo "url=${url}"
    local -a sha_args=()
    [[ -n "${HDIFFPATCH_SHA256:-}" ]] && sha_args=(--sha256 "${HDIFFPATCH_SHA256}")
    python3 "${ROOT}/scripts/fetch_hdiffpatch.py" "${dir}/hdiffpatch.zip" "${dir}" "${sha_args[@]}"
  } > "${RELEASE}/hdiffpatch-version.txt"
  log "HDiffPatch: $(tr '\n' ' ' < "${RELEASE}/hdiffpatch-version.txt")"
  HDIFFZ="${dir}/hdiffz"
  HPATCHZ_HOST="${dir}/hpatchz"
  [[ -x "${HDIFFZ}" && -x "${HPATCHZ_HOST}" ]] || die "HDiffPatch archive did not give hdiffz and hpatchz"
}

save_variant() {
  local name="$1"
  [[ -s "${RELEASE}/Image" ]] || die "patch-menu needs a plain Image, but the ${name} build produced none"
  mkdir -p "${SRC}/variants"
  cp -f "${RELEASE}/Image" "${SRC}/variants/Image_${name}"
  log "Variant ${name}: $(sha1sum "${SRC}/variants/Image_${name}" | awk '{print $1}')"
}

reset_kernel_tree() {
  # Back to a plain checkout, so the next manager does not stack on top of the last one.
  # out/ stays, so the build remains incremental.
  git -C "${KERNEL_DIR}" rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "The kernel tree is not a git checkout; cannot switch managers"
  rm -rf "${KERNEL_DIR}/KernelSU" "${KERNEL_DIR}/KernelSU-Next" \
    "${KERNEL_DIR}/drivers/kernelsu" "${KERNEL_DIR}/common/drivers/kernelsu" \
    "${KERNEL_DIR}/out/drivers/kernelsu" "${KERNEL_DIR}/out/common/drivers/kernelsu"
  git -C "${KERNEL_DIR}" checkout -q -- .
  git -C "${KERNEL_DIR}" clean -ffdq -e out
}

load_manager() {
  local key="$1" susfs_flag="${2:-${SUSFS_REQUESTED}}"
  python3 "${ROOT}/scripts/plan.py" manager-env --manager "${key}" --susfs "${susfs_flag}" \
    --manager-ref "${MANAGER_REF_INPUT}" --susfs-ksu-ref "${SUSFS_KSU_REF:-}" \
    --out "${SRC}/manager-${key}.env"
  # shellcheck disable=SC1090
  source "${SRC}/manager-${key}.env"
}

build_patch_variants() {
  [[ "${MANAGER}" != "none" ]] || die "build_scope=image-menu needs a root manager"
  [[ "${BUILD_SCOPE}" == "image-only" ]] || die "build_scope=image-menu needs an image-only build"
  local -a managers displays
  read -r -a managers <<< "${MANAGER_LIST:-${MANAGER}}"
  local key first=true any_susfs=false
  rm -rf "${SRC}/variants" "${SRC}/menu"
  mkdir -p "${SRC}/menu"
  : > "${SRC}/menu/entries.txt"
  : > "${RELEASE}/manager-commits.txt"
  : > "${RELEASE}/manager-versions.txt"
  # Same build number and timestamp in every variant, so the diffs only hold real changes.
  export KBUILD_BUILD_VERSION=1
  local build_ts
  build_ts="$(date -u)"
  export KBUILD_BUILD_TIMESTAMP="${build_ts}"
  if [[ "${LTO}" == "full" && "${#managers[@]}" -gt 1 ]]; then
    log "::warning::${#managers[@]} managers with lto=full means $(( 1 + 2 * ${#managers[@]} )) full-LTO links in one job; lto=thin is much safer on a 16 GB runner"
  fi

  # This source's drivers/Kconfig includes drivers/kernelsu/Kconfig even when CONFIG_KSU is off.
  # Bootstrap the first selected manager so that the Kconfig include exists for the stock defconfig.
  # The stock .config still keeps CONFIG_KSU disabled; this is only a source-tree prerequisite.
  load_manager "${managers[0]}" false
  log "Preparing manager Kconfig for the stock variant: ${MANAGER_DISPLAY}"
  apply_manager

  # NoMount, Droidspaces, and custom patches are part of every variant, so they go in before the stock build.
  apply_nomount
  apply_droidspaces
  apply_custom_patches

  log "Variant stock (no manager)"
  MANAGER=none
  ENABLE_SUSFS=false
  rm -f "${RELEASE}"/Image*
  make_kernel
  save_variant stock

  # Remove the bootstrap manager and all temporary source changes before building menu variants.
  # Reapply NoMount because reset_kernel_tree restores tracked files and removes untracked files.
  log "Resetting the kernel tree after the stock variant"
  reset_kernel_tree
  apply_nomount
  apply_droidspaces
  apply_custom_patches

  # One manager after the other, each on a clean tree: manager only, then manager plus SUSFS.
  for key in "${managers[@]}"; do
    load_manager "${key}" "${SUSFS_REQUESTED}"
    local wants_susfs="${ENABLE_SUSFS}" susfs_manager_ref="${MANAGER_REF}"
    load_manager "${key}" false
    local plain_manager_ref="${MANAGER_REF}"
    ENABLE_SUSFS=false
    if [[ "${first}" != "true" ]]; then
      log "Resetting the kernel tree before ${MANAGER_DISPLAY}"
      reset_kernel_tree
      apply_nomount
      apply_droidspaces
      apply_custom_patches
    fi
    first=false
    log "Variant ${key}: ${MANAGER_DISPLAY}"
    apply_manager
    record_manager_commit
    printf '%s=%s\n' "${key}" "$(tr -d '[:space:]' < "${RELEASE}/manager-commit.txt")" >> "${RELEASE}/manager-commits.txt"
    rm -f "${RELEASE}"/Image*
    make_kernel
    record_manager_version
    printf '%s=%s\n' "${key}" "$(tr -d '[:space:]' < "${RELEASE}/manager-version.txt")" >> "${RELEASE}/manager-versions.txt"
    save_variant "${key}"
    if [[ "${wants_susfs}" == "true" ]]; then
      log "Variant ${key}-susfs: ${MANAGER_DISPLAY} + SUSFS"
      if [[ "${susfs_manager_ref}" != "${plain_manager_ref}" ]]; then
        log "Switching ${MANAGER_DISPLAY} ref for SUSFS variant: ${plain_manager_ref} -> ${susfs_manager_ref}"
        reset_kernel_tree
        apply_nomount
        apply_droidspaces
        apply_custom_patches
        load_manager "${key}" "${SUSFS_REQUESTED}"
        apply_manager
        record_manager_commit
        printf '%s-susfs=%s\n' "${key}" "$(tr -d '[:space:]' < "${RELEASE}/manager-commit.txt")" >> "${RELEASE}/manager-commits.txt"
      fi
      ENABLE_SUSFS=true
      apply_susfs
      rm -f "${RELEASE}"/Image*
      make_kernel
      if [[ "${susfs_manager_ref}" != "${plain_manager_ref}" ]]; then
        record_manager_version
        printf '%s-susfs=%s\n' "${key}" "$(tr -d '[:space:]' < "${RELEASE}/manager-version.txt")" >> "${RELEASE}/manager-versions.txt"
      fi
      save_variant "${key}-susfs"
      any_susfs=true
    fi
    printf '%s;%s;%s\n' "${key}" "${MANAGER_DISPLAY}" "${wants_susfs}" >> "${SRC}/menu/entries.txt"
    displays+=("${MANAGER_DISPLAY}")
  done

  # Describe the whole menu for the metadata and the ZIP name.
  local joined_displays="" name
  for name in "${displays[@]}"; do joined_displays+="${joined_displays:+, }${name}"; done
  MANAGER="${managers[*]}"
  MANAGER="${MANAGER// /,}"
  MANAGER_DISPLAY="${joined_displays}"
  MANAGER_REPO=""
  MANAGER_REF=""
  ENABLE_SUSFS="${any_susfs}"
  paste -sd, "${RELEASE}/manager-commits.txt" > "${RELEASE}/manager-commit.txt"
  paste -sd, "${RELEASE}/manager-versions.txt" > "${RELEASE}/manager-version.txt"
  # Keep the stock image as release/Image: it is the one inside the ZIP.
  cp -f "${SRC}/variants/Image_stock" "${RELEASE}/Image"
}

package_patch_zip() {
  local ak="${ROOT}/ak3-work" v="${SRC}/variants"
  rm -rf "${ak}"
  clone_ref "${ANYKERNEL_REPO}" "${ak}" "${ANYKERNEL_REF}"
  git -C "${ak}" rev-parse HEAD > "${RELEASE}/anykernel-commit.txt"
  build_hdiffz

  local version
  version="$(tr -d '\n' < "${RELEASE}/susfs-version.txt" 2>/dev/null || true)"
  local string="${DEVICE} ${SOURCE_DISPLAY}"
  [[ -n "${KERNEL_NAME}" ]] && string="${string} (${KERNEL_NAME#-})"
  string="${string} menu: ${MANAGER_DISPLAY}"
  [[ "${ENABLE_SUSFS}" == "true" ]] && string="${string} + susfs"
  [[ "${ENABLE_DROIDSPACES}" == "true" ]] && string="${string} + droidspaces"
  [[ -n "${version}" ]] && string="${string} ${version}"
  AK_KERNEL_STRING="${string}" AK_DEVICE_NAME_1="${DEVICE_NAME_1}" AK_DEVICE_NAME_2="${DEVICE_NAME_2}" \
    python3 "${ROOT}/scripts/render_ak3.py" "${ROOT}/ak3/anykernel-patch.sh" "${ak}/anykernel.sh"
  if [[ -z "${DEVICE_NAME_2}" ]]; then
    sed -i '/^device.name2=/d' "${ak}/anykernel.sh"
  fi

  cp -f "${v}/Image_stock" "${ak}/Image"
  mkdir -p "${ak}/bs_patches"
  local sha_stock
  sha_stock="$(sha1sum "${v}/Image_stock" | awk '{print $1}')"
  printf 'SHA1_STOCK="%s"\n' "${sha_stock}" > "${ak}/bs_patches/sha1.env"

  make_diff() {
    local name="$1" new="$2" want="$3" out="${ak}/bs_patches/$1.p" check="${SRC}/diff-check.bin"
    "${HDIFFZ}" -m-1 -SD -c-zstd-21-24 -d -f "${v}/Image_stock" "${new}" "${out}" >/dev/null
    "${HPATCHZ_HOST}" -f "${v}/Image_stock" "${out}" "${check}" >/dev/null
    [[ "$(sha1sum "${check}" | awk '{print $1}')" == "${want}" ]] || die "${name}.p does not rebuild the ${name} image"
    rm -f "${check}"
    log "${name}.p: $(stat -c%s "${out}") bytes"
  }

  # bs_patches/managers.txt: key;display name;sha1 of the manager image;sha1 of the SUSFS image or "-"
  local key display wants sha_m sha_s shown=""
  : > "${ak}/bs_patches/managers.txt"
  while IFS=';' read -r key display wants; do
    sha_m="$(sha1sum "${v}/Image_${key}" | awk '{print $1}')"
    [[ "${sha_m}" != "${sha_stock}" ]] || die "The ${display} image is identical to the stock image"
    make_diff "${key}" "${v}/Image_${key}" "${sha_m}"
    sha_s="-"
    if [[ "${wants}" == "true" ]]; then
      sha_s="$(sha1sum "${v}/Image_${key}-susfs" | awk '{print $1}')"
      make_diff "${key}-susfs" "${v}/Image_${key}-susfs" "${sha_s}"
    fi
    printf '%s;%s;%s;%s\n' "${key}" "${display}" "${sha_m}" "${sha_s}" >> "${ak}/bs_patches/managers.txt"
    shown+="${shown:+, }\`${key}.p\`"
    [[ "${wants}" == "true" ]] && shown+=", \`${key}-susfs.p\`"
  done < "${SRC}/menu/entries.txt"

  local -a menu_audit_args=(
    --image "${RELEASE}/Image"
    --patch-dir "${ak}/bs_patches"
    --output "${RELEASE}/kernel-audit.json"
  )
  [[ -f "${KERNEL_DIR}/out/.config" ]] && menu_audit_args+=(--config-file "${KERNEL_DIR}/out/.config")
  python3 "${ROOT}/scripts/audit_kernel.py" "${menu_audit_args[@]}" || true

  cp -f "${ROOT}/ak3/tools-extra/hpatchz" "${ROOT}/ak3/tools-extra/keycheck" "${ak}/tools/"
  chmod 755 "${ak}/tools/hpatchz" "${ak}/tools/keycheck"
  rm -rf "${ak}/.git" "${ak}/README.md" "${ak}/"*.placeholder
  local name="${DEVICE}-${SOURCE_KEY}-multi-${BUILD_DATE}.zip"
  (
    cd "${ak}"
    zip -r9 "${RELEASE}/${name}" . -x '.git/*'
  )
  audit_zip "${RELEASE}/${name}" menu
  ( cd "${RELEASE}" && sha256sum "${name}" > "${name}.sha256" )
  package_boot_img "${v}/Image_stock" "boot-${name%.zip}-stock.img"
  write_build_metadata "${name}" "${shown}"
  log "Packaged ${name}"
}

persist_stage_env() {
  {
    printf 'KERNEL_DIR=%q\n' "${KERNEL_DIR}"
    printf 'TOOLCHAIN_BIN=%q\n' "${TOOLCHAIN_BIN}"
    printf 'AK3_STYLE=%q\n' "${AK3_STYLE}"
    printf 'BUILD_SCOPE=%q\n' "${BUILD_SCOPE}"
    printf 'DEFCONFIG_MODE=%q\n' "${DEFCONFIG_MODE}"
    printf 'DEFCONFIG_SINGLE=%q\n' "${DEFCONFIG_SINGLE:-}"
    printf 'BUILD_START_EPOCH=%q\n' "${BUILD_START_EPOCH:-$(date +%s)}"
  } > "${STAGE_ENV_FILE}"
  if [[ -n "${GITHUB_PATH:-}" && -n "${TOOLCHAIN_BIN:-}" && -d "${TOOLCHAIN_BIN}" ]]; then
    printf '%s\n' "${TOOLCHAIN_BIN}" >> "${GITHUB_PATH}"
  fi
}

menu_stock_stage() {
  [[ "${MANAGER}" != "none" ]] || die "build_scope=image-menu needs a root manager"
  [[ "${BUILD_SCOPE}" == "image-only" ]] || die "build_scope=image-menu needs an image-only build"
  local -a managers
  read -r -a managers <<< "${MANAGER_LIST:-${MANAGER}}"
  rm -rf "${SRC}/variants" "${SRC}/menu"
  mkdir -p "${SRC}/menu"
  : > "${SRC}/menu/entries.txt"
  : > "${RELEASE}/manager-commits.txt"
  : > "${RELEASE}/manager-versions.txt"
  date -u > "${SRC}/menu/timestamp.txt"
  export KBUILD_BUILD_VERSION=1
  local menu_ts
  menu_ts="$(cat "${SRC}/menu/timestamp.txt")"
  export KBUILD_BUILD_TIMESTAMP="${menu_ts}"
  if [[ "${LTO}" == "full" && "${#managers[@]}" -gt 1 ]]; then
    log "::warning::${#managers[@]} managers with lto=full means $(( 1 + 2 * ${#managers[@]} )) full-LTO links in one job; lto=thin is much safer on a 16 GB runner"
  fi
  load_manager "${managers[0]}" false
  log "Preparing manager Kconfig for the stock variant: ${MANAGER_DISPLAY}"
  apply_manager
  if [[ ! -e "${KERNEL_DIR}/fs/nomount/Kconfig" && ! -L "${KERNEL_DIR}/fs/nomount" ]]; then
    apply_nomount
  fi
  apply_droidspaces
  apply_custom_patches
  log "Variant stock (no manager)"
  MANAGER=none
  ENABLE_SUSFS=false
  rm -f "${RELEASE}"/Image*
  make_kernel
  save_variant stock
  log "Resetting the kernel tree after the stock variant"
  reset_kernel_tree
  apply_nomount
  apply_droidspaces
  apply_custom_patches
}

menu_manager_stage() {
  local key="$1" want_susfs="$2"
  [[ -n "${key}" ]] || die "BUILD_STAGE=menu-manager requires STAGE_MANAGER"
  export KBUILD_BUILD_VERSION=1
  local menu_ts
  menu_ts="$(cat "${SRC}/menu/timestamp.txt")"
  export KBUILD_BUILD_TIMESTAMP="${menu_ts}"
  load_manager "${key}" "${SUSFS_REQUESTED}"
  local manager_wants_susfs="${ENABLE_SUSFS}" susfs_manager_ref="${MANAGER_REF}"
  if [[ "${want_susfs}" != "true" ]]; then
    load_manager "${key}" false
    ENABLE_SUSFS=false
    reset_kernel_tree
    apply_nomount
    apply_droidspaces
    apply_custom_patches
    log "Variant ${key}: ${MANAGER_DISPLAY}"
    apply_manager
    record_manager_commit
    printf '%s=%s\n' "${key}" "$(tr -d '[:space:]' < "${RELEASE}/manager-commit.txt")" >> "${RELEASE}/manager-commits.txt"
    rm -f "${RELEASE}"/Image*
    make_kernel
    record_manager_version
    printf '%s=%s\n' "${key}" "$(tr -d '[:space:]' < "${RELEASE}/manager-version.txt")" >> "${RELEASE}/manager-versions.txt"
    save_variant "${key}"
    if [[ "${manager_wants_susfs}" != "true" || "${SUSFS_CHOICE}" == "none" || "${SUSFS_CHOICE}" == "false" ]]; then
      printf '%s;%s;false\n' "${key}" "${MANAGER_DISPLAY}" >> "${SRC}/menu/entries.txt"
    fi
  else
    if [[ "${manager_wants_susfs}" != "true" ]]; then
      log "Skipping SUSFS variant for ${MANAGER_DISPLAY} (not supported)"
      return 0
    fi
    load_manager "${key}" false
    local plain_manager_ref="${MANAGER_REF}"
    load_manager "${key}" "${SUSFS_REQUESTED}"
    reset_kernel_tree
    apply_nomount
    apply_droidspaces
    apply_custom_patches
    log "Variant ${key}-susfs: ${MANAGER_DISPLAY} + SUSFS"
    apply_manager
    if [[ "${susfs_manager_ref}" != "${plain_manager_ref}" ]]; then
      record_manager_commit
      printf '%s-susfs=%s\n' "${key}" "$(tr -d '[:space:]' < "${RELEASE}/manager-commit.txt")" >> "${RELEASE}/manager-commits.txt"
    fi
    ENABLE_SUSFS=true
    apply_susfs
    rm -f "${RELEASE}"/Image*
    make_kernel
    if [[ "${susfs_manager_ref}" != "${plain_manager_ref}" ]]; then
      record_manager_version
      printf '%s-susfs=%s\n' "${key}" "$(tr -d '[:space:]' < "${RELEASE}/manager-version.txt")" >> "${RELEASE}/manager-versions.txt"
    fi
    save_variant "${key}-susfs"
    printf '%s;%s;true\n' "${key}" "${MANAGER_DISPLAY}" >> "${SRC}/menu/entries.txt"
  fi
}

menu_package_stage() {
  local -a managers displays=()
  local key display wants any_susfs=false
  read -r -a managers <<< "${MANAGER_LIST:-${MANAGER}}"
  while IFS=';' read -r key display wants; do
    [[ -n "${key}" ]] || continue
    displays+=("${display}")
    [[ "${wants}" == "true" ]] && any_susfs=true
  done < "${SRC}/menu/entries.txt"
  local joined_displays="" name
  for name in "${displays[@]}"; do joined_displays+="${joined_displays:+, }${name}"; done
  MANAGER="${managers[*]}"
  MANAGER="${MANAGER// /,}"
  MANAGER_DISPLAY="${joined_displays}"
  MANAGER_REPO=""
  MANAGER_REF=""
  ENABLE_SUSFS="${any_susfs}"
  paste -sd, "${RELEASE}/manager-commits.txt" > "${RELEASE}/manager-commit.txt"
  paste -sd, "${RELEASE}/manager-versions.txt" > "${RELEASE}/manager-version.txt"
  cp -f "${SRC}/variants/Image_stock" "${RELEASE}/Image"
  package_patch_zip
}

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
