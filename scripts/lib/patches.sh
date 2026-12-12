# shellcheck shell=bash
# Root manager setup, SUSFS/NoMount/Droidspaces/custom patching, and uname suffix helpers for scripts/build.sh.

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

# The manager prints "-- <name> version: <number>" (or "version code: <number>" / "<number> [...]")
# while the kernel builds (KernelSU, KernelSU-Next, SukiSU-Nova, BakaSU).
# Keep only that numeric version for notifications and metadata; an empty file means it was not found.
record_manager_version() {
  local log_file="${KERNEL_DIR}/out/make-output.log" version=""
  if [[ -f "${log_file}" ]]; then
    version="$(grep -m1 -E '^-- .*SU[^:]* version( code)?: [0-9]+' "${log_file}" 2>/dev/null \
      | sed -E 's/^-- .*SU[^:]* version( code)?: ([0-9]+).*/\2/' || true)"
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
  local susfs_depth=1
  if [[ -z "${SUSFS_REF}" ]]; then
    susfs_depth=12
  fi
  rm -rf "${susfs_dir}"
  git init -q "${susfs_dir}"
  git -C "${susfs_dir}" remote add origin "${SUSFS_REPO}"
  git_fetch_retry "${susfs_dir}" "${susfs_depth}" "${SUSFS_BRANCH}" || die "Unable to fetch SUSFS branch ${SUSFS_BRANCH}"
  if [[ -n "${SUSFS_REF}" ]]; then
    git_fetch_retry "${susfs_dir}" 1 "${SUSFS_REF}" || die "Unable to fetch SUSFS ref ${SUSFS_REF}"
  fi
  git -C "${susfs_dir}" checkout -q --detach FETCH_HEAD
  git -C "${susfs_dir}" rev-parse HEAD > "${RELEASE}/susfs-commit.txt"
  log "SUSFS $(cat "${RELEASE}/susfs-commit.txt") from ${SUSFS_BRANCH}"

  local kconfig manager_root pre_ksu_sha="" post_ksu_sha=""
  kconfig="$(kconfig_path)" || die "SUSFS needs the manager Kconfig"
  manager_root="$(dirname "$(dirname "${kconfig}")")"
  pre_ksu_sha="$(git -C "${manager_root}" rev-parse HEAD 2>/dev/null || true)"

  local has_builtin_mgr_susfs=false has_builtin_kernel_susfs=false
  if grep -q '^config KSU_SUSFS$' "${kconfig}"; then
    has_builtin_mgr_susfs=true
  fi
  if grep -q 'susfs\.o' "${KERNEL_DIR}/fs/Makefile"; then
    has_builtin_kernel_susfs=true
  fi

  local kernel_patch="${susfs_dir}/kernel_patches/50_add_susfs_in_gki-${SUSFS_BRANCH#gki-}.patch"
  if [[ -f "${ROOT}/scripts/susfs_autofix.py" ]]; then
    local -a autofix_args=(
      --kernel-dir "${KERNEL_DIR}"
      --susfs-dir "${susfs_dir}"
      --susfs-branch "${SUSFS_BRANCH}"
      --manager-dir "${manager_root}"
      --manager-repo "${MANAGER_REPO}"
      --patch-config "${ROOT}/config/patch.json"
      --diff-out "${RELEASE}/susfs-autofix.diff"
      --report-out "${RELEASE}/autofix-report.txt"
    )
    if [[ "${has_builtin_mgr_susfs}" == "true" ]]; then
      autofix_args+=(--skip-manager-patch)
    fi
    if [[ "${has_builtin_kernel_susfs}" == "true" ]]; then
      autofix_args+=(--skip-kernel-patch)
    fi
    if [[ "${MANAGER}" == "kernelsu" && -z "${MANAGER_REF_OVERRIDE:-}" && -z "${MANAGER_REF_INPUT:-}" ]]; then
      autofix_args+=(--allow-ksu-sync)
    fi
    if [[ -z "${SUSFS_REF}" ]]; then
      autofix_args+=(--allow-susfs-rollback)
    fi
    python3 "${ROOT}/scripts/susfs_autofix.py" "${autofix_args[@]}" || true
    git -C "${susfs_dir}" rev-parse HEAD > "${RELEASE}/susfs-commit.txt"
    post_ksu_sha="$(git -C "${manager_root}" rev-parse HEAD 2>/dev/null || true)"
    if [[ -n "${post_ksu_sha}" && "${post_ksu_sha}" != "${pre_ksu_sha}" ]]; then
      log "Official KernelSU auto-synced: ${pre_ksu_sha:0:12} -> ${post_ksu_sha:0:12}"
      if [[ -d "${KERNEL_DIR}/drivers/kernelsu" && ! -L "${KERNEL_DIR}/drivers/kernelsu" && -d "${manager_root}/kernel" ]]; then
        rm -rf "${KERNEL_DIR}/drivers/kernelsu"
        cp -a "${manager_root}/kernel" "${KERNEL_DIR}/drivers/kernelsu"
      fi
      record_manager_commit
    fi
  elif [[ "${has_builtin_kernel_susfs}" != "true" && -f "${ROOT}/scripts/apply_susfs_compat.py" && -f "${kernel_patch}" ]]; then
    python3 "${ROOT}/scripts/apply_susfs_compat.py" \
      --kernel-dir "${KERNEL_DIR}" \
      --patch "${kernel_patch}" \
      --diff-out "${RELEASE}/susfs-autofix.diff" \
      --report-out "${RELEASE}/autofix-report.txt" || true
  fi

  if [[ "${has_builtin_mgr_susfs}" != "true" ]]; then
    local hook="${susfs_dir}/kernel_patches/KernelSU/10_enable_susfs_for_ksu.patch"
    apply_patch "${manager_root}" "${hook}" \
      || die "SUSFS manager patch does not apply on ${MANAGER_REPO}@${MANAGER_REF}. See the hunks above. A fork that changed the same files cannot take the official patch, and pinning an older fork commit will not help; use another manager or enable_susfs=false."
  else
    log "Manager already has KSU_SUSFS; skipping 10_enable_susfs_for_ksu.patch"
  fi

  if [[ "${has_builtin_kernel_susfs}" == "true" ]]; then
    log "Kernel already references susfs.o; skipping the kernel SUSFS patch"
  else
    apply_patch "${KERNEL_DIR}" "${kernel_patch}" \
      || die "SUSFS kernel patch failed for ${SUSFS_BRANCH}. Check ${kernel_patch}"
    cp -a "${susfs_dir}/kernel_patches/fs/." "${KERNEL_DIR}/fs/"
    cp -a "${susfs_dir}/kernel_patches/include/linux/." "${KERNEL_DIR}/include/linux/"
  fi
  if [[ -f "${KERNEL_DIR}/include/linux/susfs.h" ]]; then
    grep -m1 'SUSFS_VERSION' "${KERNEL_DIR}/include/linux/susfs.h" | tee "${RELEASE}/susfs-version.txt" || true
  elif [[ -f "${susfs_dir}/kernel_patches/include/linux/susfs.h" ]]; then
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
    if [[ "${UNAME_HASH}" == "true" ]]; then
      scm="${aospa_suffix}"
    fi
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
