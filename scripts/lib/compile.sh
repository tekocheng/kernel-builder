# shellcheck shell=bash
# Kernel configuration, KCFI/LTO fixup, compilation, and techpack module build for scripts/build.sh.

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
  root_dir="${ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
  python3 "${root_dir}/scripts/apply_kcfi_full_lto.py" \
    --kernel-dir "${KERNEL_DIR}" \
    --config-file "${out}/.config" \
    --lto "${LTO}"
}

make_kernel() {
  unset LOCALVERSION LD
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

  # AOSPA uname style: the name comes from the source branch unless kernel_name is set, and the 3-repo hash
  # suffix replaces -g<hash> and -ab<run id> (or is omitted cleanly when UNAME_HASH=false for 5.10.xxx-<branch>).
  # It needs the three manifest checkouts, so other sources fall back.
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
  if [[ -f "${ROOT}/scripts/autofix_build.py" ]]; then
    local -a kc_heal_args=(
      --kernel-dir "${KERNEL_DIR}"
      --config-file "${out}/.config"
      --env-out "${SRC}/kconfig-heal.env"
      --report-out "${RELEASE}/autofix-report.txt"
    )
    [[ "${MANAGER}" != "none" ]] && kc_heal_args+=(--require "KSU=y|m")
    [[ "${ENABLE_SUSFS}" == "true" ]] && kc_heal_args+=(--require "KSU_SUSFS=y")
    [[ "${BUILTIN_NOMOUNT}" != "true" && "${ENABLE_NOMOUNT}" == "true" ]] && kc_heal_args+=(--require "NOMOUNT=y")
    if [[ "${ENABLE_DROIDSPACES}" == "true" ]]; then
      kc_heal_args+=(
        --require "SYSVIPC=y"
        --require "POSIX_MQUEUE=y"
        --require "IPC_NS=y"
        --require "PID_NS=y"
        --require "DEVTMPFS=y"
      )
    fi
    [[ -n "${EXTRA_KCONFIG:-}" ]] && kc_heal_args+=(--extra-kconfig "${EXTRA_KCONFIG}")
    rm -f "${SRC}/kconfig-heal.env"
    python3 "${ROOT}/scripts/autofix_build.py" heal-kconfig "${kc_heal_args[@]}" || true
    if [[ -s "${SRC}/kconfig-heal.env" ]]; then
      local KCONFIG_HEALED="false"
      # shellcheck disable=SC1090,SC1091
      source "${SRC}/kconfig-heal.env"
      if [[ "${KCONFIG_HEALED}" == "true" ]]; then
        make -C "${KERNEL_DIR}" "${common[@]}" olddefconfig
      fi
    fi
  fi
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
  if [[ "${BUILTIN_NOMOUNT}" != "true" && "${ENABLE_NOMOUNT}" == "true" ]] && ! grep -q '^CONFIG_NOMOUNT=y$' "${out}/.config"; then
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
for arg in "\$@"; do
  if [[ "\$arg" == "--version" || "\$arg" == "-v" || "\$arg" == "-V" ]]; then
    exec ld.lld "\$@"
  fi
done
exec ld.lld "\$@" --thinlto-jobs=${jobs_lto} "--thinlto-cache-dir=${cache}"
EOF
    chmod +x "${wrapper}"
    export LD="${wrapper}"
    common+=(LD="${wrapper}")
    log "ThinLTO jobs=${jobs_lto} (host RAM ~${mem_gib} GiB)"
  elif [[ "${LTO}" == "full" ]]; then
    local default_full_threads=2 mem_gib=0
    if [[ -r /proc/meminfo ]]; then
      mem_gib="$(awk '/^MemTotal:/ {printf "%d", $2 / 1048576}' /proc/meminfo 2>/dev/null || echo 0)"
    fi
    if (( mem_gib > 18 )); then
      default_full_threads="$(nproc --all)"
      (( default_full_threads > 4 )) && default_full_threads=4
    fi
    local full_wrapper="${SRC}/ld-fulllto-wrapper" lld_threads="${FULLLTO_THREADS:-${default_full_threads}}"
    cat > "${full_wrapper}" <<EOF
#!/bin/bash
for arg in "\$@"; do
  if [[ "\$arg" == "--version" || "\$arg" == "-v" || "\$arg" == "-V" ]]; then
    exec ld.lld "\$@"
  fi
done
exec ld.lld "\$@" --threads=${lld_threads}
EOF
    chmod +x "${full_wrapper}"
    export LD="${full_wrapper}"
    common+=(LD="${full_wrapper}")
    log "Full LTO ld.lld threads=${lld_threads} (host RAM ~${mem_gib} GiB)"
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
  run_kernel_make() {
    local make_jobs="$1" extra_kcflags="${2:-}" append_log="${3:-false}"
    local -a make_cmd=("${make_prefix[@]}" make -C "${KERNEL_DIR}" -j"${make_jobs}" "${common[@]}")
    if [[ -n "${extra_kcflags}" ]]; then
      make_cmd+=("KCFLAGS=${KCFLAGS:+${KCFLAGS} }${extra_kcflags}")
    fi
    make_cmd+=("${targets[@]}")
    if [[ "${append_log}" == "true" ]]; then
      (
        echo 500 > /proc/self/oom_score_adj 2>/dev/null || true
        exec "${make_cmd[@]}"
      ) 2>&1 | tee -a "${out}/make-output.log"
    else
      (
        echo 500 > /proc/self/oom_score_adj 2>/dev/null || true
        exec "${make_cmd[@]}"
      ) 2>&1 | tee "${out}/make-output.log"
    fi
  }

  if ! run_kernel_make "${jobs}" "" "false"; then
    local heal_env="${SRC}/compile-heal.env"
    rm -f "${heal_env}"
    if [[ -f "${ROOT}/scripts/autofix_build.py" ]]; then
      python3 "${ROOT}/scripts/autofix_build.py" diagnose-compile \
        --log "${out}/make-output.log" \
        --current-jobs "${jobs}" \
        --env-out "${heal_env}" \
        --report-out "${RELEASE}/autofix-report.txt" || true
    fi
    if [[ -s "${heal_env}" ]]; then
      local AUTOFIX_SHOULD_RETRY="false" AUTOFIX_KCFLAGS="" AUTOFIX_CLEAR_CACHE="false" AUTOFIX_REDUCE_JOBS="false" AUTOFIX_RETRY_JOBS="${jobs}" AUTOFIX_REASON=""
      # shellcheck disable=SC1090
      source "${heal_env}"
      if [[ "${AUTOFIX_SHOULD_RETRY}" == "true" ]]; then
        log "::warning::Compile auto-heal triggered (1x retry): ${AUTOFIX_REASON}"
        if [[ "${AUTOFIX_CLEAR_CACHE}" == "true" ]]; then
          if command -v ccache >/dev/null 2>&1; then
            ccache -C >/dev/null 2>&1 || true
          fi
          rm -rf "${HOME}/.cache/thinlto"
          find "${out}" -name '*.o' -delete 2>/dev/null || true
        fi
        local retry_jobs="${jobs}"
        if [[ "${AUTOFIX_REDUCE_JOBS}" == "true" && "${AUTOFIX_RETRY_JOBS}" =~ ^[0-9]+$ && "${AUTOFIX_RETRY_JOBS}" -ge 1 ]]; then
          retry_jobs="${AUTOFIX_RETRY_JOBS}"
          if [[ "${LTO}" == "thin" && -n "${wrapper:-}" && -f "${wrapper}" ]]; then
            sed -i -E 's/--thinlto-jobs=[0-9]+/--thinlto-jobs=2/g' "${wrapper}" || true
          elif [[ "${LTO}" == "full" && -n "${full_wrapper:-}" && -f "${full_wrapper}" ]]; then
            sed -i -E 's/--threads=[0-9]+/--threads=2/g' "${full_wrapper}" || true
          fi
        fi
        run_kernel_make "${retry_jobs}" "${AUTOFIX_KCFLAGS}" "true"
      else
        return 1
      fi
    else
      return 1
    fi
  fi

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
