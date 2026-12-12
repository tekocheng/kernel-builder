# shellcheck shell=bash
# Kernel tree checkout, defconfig auto-detection, and toolchain fetching for scripts/build.sh.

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
      row="${1%$'"'"'\r'"'"'}"
      [[ "${row}" == *$'"'"'\t'"'"'* ]] || exit 0
      u="${row%%$'"'"'\t'"'"'*}"
      rest="${row#*$'"'"'\t'"'"'}"
      r="${rest%%$'"'"'\t'"'"'*}"
      p="${rest#*$'"'"'\t'"'"'}"
      [[ -n "${u}" ]] || exit 0
      clone_manifest_project_row "${u}" "${r}" "${p}"
    ' _ {} < "${RELEASE}/projects.tsv"
    while IFS= read -r _row; do
      _row="${_row%$'\r'}"
      [[ "${_row}" == *$'\t'* ]] || continue
      url="${_row%%$'\t'*}"
      _rest="${_row#*$'\t'}"
      rev="${_rest%%$'\t'*}"
      path="${_rest#*$'\t'}"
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
      while IFS= read -r _row; do
        _row="${_row%$'\r'}"
        [[ "${_row}" == *$'\t'* ]] || continue
        repo="${_row%%$'\t'*}"
        _rest="${_row#*$'\t'}"
        ref="${_rest%%$'\t'*}"
        dest="${_rest#*$'\t'}"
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
