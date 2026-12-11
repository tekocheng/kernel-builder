# shellcheck shell=bash
# Shared utility, git, path-safety, stage-env, and AOSPA naming helpers for scripts/build.sh.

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
  local tsv="${RELEASE}/project-commits.tsv" name fallback
  [[ -s "${tsv}" ]] || return 0
  name="$(awk -F'\t' -v p="${KERNEL_PATH}" '$1 == p { n = $3; sub(/.*\//, "", n); print n; exit }' "${tsv}")"
  # A branch name only: a commit id (e.g. pinned source_ref on /rebuild) would make a poor kernel name.
  if [[ "${name}" =~ ^[A-Za-z0-9._-]+$ && ! "${name}" =~ ^[0-9a-fA-F]{12,40}$ ]]; then
    printf '%s' "${name}"
    return 0
  fi
  # When source_ref pins the kernel project to a commit SHA, preserve the manifest branch name (e.g. calcite).
  fallback="${MANIFEST_REF:-}"
  fallback="${fallback##*/}"
  if [[ -n "${fallback}" && "${fallback}" =~ ^[A-Za-z0-9._-]+$ && ! "${fallback}" =~ ^[0-9a-fA-F]{12,40}$ ]]; then
    printf '%s' "${fallback}"
  fi
}
