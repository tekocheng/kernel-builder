# shellcheck shell=bash
# Patch-menu multi-variant build, reset, binary diff packaging, and staged menu helpers for scripts/build.sh.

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
