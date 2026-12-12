# shellcheck shell=bash
# Packaging, ZIP auditing, boot.img creation, build stats/metadata, and HDiffPatch download for scripts/build.sh.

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

bundle_ntsync_extra() {
  local ak_dir="$1"
  local cfg_file="${2:-${KERNEL_DIR}/out/.config}"
  # Only bundle extras/ntsync.sh when CONFIG_NTSYNC=y (built-in); AK3 does not install/load ntsync.ko.
  if [[ -f "${cfg_file}" && -f "${ROOT}/ak3/extras/ntsync.sh" ]] && grep -Eq '^CONFIG_NTSYNC=y$' "${cfg_file}"; then
    mkdir -p "${ak_dir}/extras"
    cp -f "${ROOT}/ak3/extras/ntsync.sh" "${ak_dir}/extras/ntsync.sh"
    chmod 755 "${ak_dir}/extras/ntsync.sh"
    log "Bundled optional NTSYNC boot script (extras/ntsync.sh)"
  fi
}

bundle_tweaks_extra() {
  local ak_dir="$1"
  local cfg_file="${2:-${KERNEL_DIR}/out/.config}"
  [[ "${ENABLE_POST_BOOT_TWEAKS:-false}" == "true" ]] || return 0
  [[ -f "${cfg_file}" ]] || return 0
  local has_mglru=0 has_bbr=0 has_zstd=0 has_lz4=0
  grep -Eq '^CONFIG_LRU_GEN=y$' "${cfg_file}" && has_mglru=1
  grep -Eq '^CONFIG_TCP_CONG_BBR=y$' "${cfg_file}" && has_bbr=1
  if grep -Eq '^CONFIG_ZRAM=(y|m)$' "${cfg_file}"; then
    grep -Eq '^CONFIG_(CRYPTO_ZSTD|ZRAM_DEF_COMP_ZSTD)=(y|m)$' "${cfg_file}" && has_zstd=1
    grep -Eq '^CONFIG_(CRYPTO_LZ4|ZRAM_DEF_COMP_LZ4)=(y|m)$' "${cfg_file}" && has_lz4=1
  fi
  if (( has_mglru + has_bbr + has_zstd + has_lz4 > 0 )); then
    mkdir -p "${ak_dir}/extras"
    cat > "${ak_dir}/extras/tweaks.env" <<EOF
HAS_MGLRU=${has_mglru}
HAS_BBR=${has_bbr}
HAS_ZSTD=${has_zstd}
HAS_LZ4=${has_lz4}
EOF
    log "Bundled optional post-boot tweaks descriptor (extras/tweaks.env: mglru=${has_mglru} bbr=${has_bbr} zstd=${has_zstd} lz4=${has_lz4})"
  fi
}

bundle_restore_extra() {
  local ak_dir="$1"
  local dev_key="${2:-${DEVICE:-marble}}"
  local dev_1="${3:-${DEVICE_NAME_1:-marble}}"
  local dev_2="${4:-${DEVICE_NAME_2:-}}"
  local build_user="${5:-${KBUILD_BUILD_USER:-}}"
  local build_host="${6:-${KBUILD_BUILD_HOST:-}}"
  [[ -f "${ROOT}/ak3/restore-boot.sh" ]] || return 0
  [[ -f "${ak_dir}/META-INF/com/google/android/update-binary" ]] || return 0
  [[ -f "${ak_dir}/META-INF/com/google/android/updater-script" ]] || return 0
  local rdir="${ak_dir}/extras/restore"
  mkdir -p "${rdir}/META-INF/com/google/android"
  cp -f "${ak_dir}/META-INF/com/google/android/update-binary" "${rdir}/META-INF/com/google/android/update-binary"
  cp -f "${ak_dir}/META-INF/com/google/android/updater-script" "${rdir}/META-INF/com/google/android/updater-script"
  chmod 755 "${rdir}/META-INF/com/google/android/update-binary"
  AK_KERNEL_STRING="Restore Original Kernel (${dev_key})" \
  AK_DEVICE_NAME_1="${dev_1}" \
  AK_DEVICE_NAME_2="${dev_2}" \
    python3 "${ROOT}/scripts/render_ak3.py" "${ROOT}/ak3/restore-boot.sh" "${rdir}/anykernel.sh"
  if [[ -z "${dev_2}" ]]; then
    sed -i '/^device\.name2=/d' "${rdir}/anykernel.sh"
  fi
  chmod 755 "${rdir}/anykernel.sh"
  local user_lc="${build_user,,}"
  if [[ -n "${build_user}" && -n "${build_host}" && "${user_lc}" != "kleaf" && "${user_lc}" != "android-build" && "${user_lc}" != "build-user" && "${user_lc}" != "root" ]]; then
    printf '%s@%s\n' "${build_user}" "${build_host}" > "${rdir}/builder-identity.txt"
  fi
  log "Bundled on-device first-install restore ZIP template (extras/restore/)"
}

bundle_check_extra() {
  local ak_dir="$1"
  if [[ -f "${ROOT}/ak3/extras/kb-check.sh" ]]; then
    mkdir -p "${ak_dir}/extras"
    cp -f "${ROOT}/ak3/extras/kb-check.sh" "${ak_dir}/extras/kb-check.sh"
    chmod 755 "${ak_dir}/extras/kb-check.sh"
    log "Bundled on-device health check script (extras/kb-check.sh)"
  fi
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
  version="$(sed -n 's/.*"\([^"]*\)".*/\1/p' "${RELEASE}/susfs-version.txt" 2>/dev/null | head -n 1 || true)"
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
  # keycheck lets the installer ask for Vol+ confirmation before a kernel-series change (e.g. 5.10 -> 6.6).
  if [[ -f "${ROOT}/ak3/tools-extra/keycheck" ]]; then
    mkdir -p "${ak}/tools"
    cp -f "${ROOT}/ak3/tools-extra/keycheck" "${ak}/tools/keycheck"
    chmod 755 "${ak}/tools/keycheck"
  fi
  bundle_ntsync_extra "${ak}" "${KERNEL_DIR}/out/.config"
  bundle_tweaks_extra "${ak}" "${KERNEL_DIR}/out/.config"
  bundle_restore_extra "${ak}"
  bundle_check_extra "${ak}"
  rm -rf "${ak}/.git" "${ak}/README.md" "${ak}/"*.placeholder
  local name="${DEVICE}-${SOURCE_KEY}-${MANAGER}-${BUILD_DATE}.zip"
  (
    cd "${ak}"
    zip -r9 "${RELEASE}/${name}" . -x '.git/*'
  )
  audit_zip "${RELEASE}/${name}"
  verify_packaged_zip "${RELEASE}/${name}" plain
  ( cd "${RELEASE}" && sha256sum "${name}" > "${name}.sha256" )
  package_boot_img "${image}" "boot-${name%.zip}.img"
  write_build_metadata "${name}"
  log "Packaged ${name}"
}

verify_packaged_zip() {
  local zip_path="$1" kind="${2:-plain}" cfg_file="${3:-${KERNEL_DIR}/out/.config}"
  local -a verify_args=("${zip_path}" --kind "${kind}" --post-boot-tweaks "${ENABLE_POST_BOOT_TWEAKS:-false}")
  [[ -f "${ROOT}/ak3/restore-boot.sh" ]] && verify_args+=(--expect-restore)
  [[ -f "${cfg_file}" ]] && verify_args+=(--config-file "${cfg_file}")
  python3 "${ROOT}/scripts/verify_ak3_zip.py" "${verify_args[@]}" || die "AK3 ZIP integrity verification failed: $(basename "${zip_path}")"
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
