#!/usr/bin/env bash
# Dedicated Melt kernel builder for Pzqqt/android_kernel_xiaomi_marble
# (branch melt-rebase-4LazyGoogle), modeled after Pzqqt's build_bouquet.sh.
set -euo pipefail

KDIR="${KDIR:-$(pwd)}"
DEFCONFIG="${DEFCONFIG:-marble_defconfig}"
OUTPUT_DIR="${OUTPUT_DIR:-$HOME/melt-out}"
CLANG_PATH="${CLANG_PATH:-$HOME/build_toolchain/llvm-23.1.7-x86_64/bin}"
KERNELSU_REPO="${KERNELSU_REPO:-$HOME/KernelSU}"
SUSFS_REPO="${SUSFS_REPO:-$HOME/susfs4ksu}"
SUSFS_BRANCH="${SUSFS_BRANCH:-gki-android12-5.10}"
USE_CCACHE="${USE_CCACHE:-true}"
USE_UNAME_HASH="${USE_UNAME_HASH:-true}"
CUSTOM_LOCALVERSION="${CUSTOM_LOCALVERSION:-}"
EXTRA_KCONFIG="${EXTRA_KCONFIG:-}"
EXTRA_KCONFIG_RECORD="${EXTRA_KCONFIG_RECORD:-}"
TOOLCHAIN_MAX_JOBS="${TOOLCHAIN_MAX_JOBS:-}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

use_defconfig="$DEFCONFIG"
no_mkclean=false
no_ccache=false
with_ksu=false
with_susfs=false
make_target=""

if [ "${USE_CCACHE}" != "true" ]; then
  no_ccache=true
fi

while [ $# -gt 0 ]; do
  case "$1" in
    --noclean) no_mkclean=true ;;
    --noccache) no_ccache=true ;;
    --ksu) with_ksu=true ;;
    --susfs)
      with_ksu=true
      with_susfs=true
      ;;
    --defconfig)
      shift
      use_defconfig="$1"
      ;;
    --)
      shift
      make_target="$*"
      break
      ;;
    *)
      echo "Usage: $0 [--noclean] [--noccache] [--ksu] [--susfs] [--defconfig <name>] [-- <make args>]" >&2
      exit 1
      ;;
  esac
  shift
done

mkdir -p "$OUTPUT_DIR"
cd "$KDIR"

clang_real="$(realpath "$CLANG_PATH")"
export PATH="${clang_real}:${PATH}"
export KBUILD_BUILD_HOST="${KBUILD_BUILD_HOST:-ubuntu}"
export KBUILD_BUILD_USER="${KBUILD_BUILD_USER:-github}"
if [ "${USE_UNAME_HASH}" = "true" ]; then
  short_sha="$(git rev-parse --short HEAD)"
  export LOCALVERSION="-${short_sha}"

  if $with_ksu; then
    while true; do
      suffix="$(tr -dc 'a-zA-Z' < /dev/urandom | head -c 3 || true)"
      if [ "${#suffix}" -eq 3 ] && ! echo "$suffix" | grep -qi 'ksu'; then
        export LOCALVERSION="${LOCALVERSION}-${suffix}"
        break
      fi
    done
  fi
else
  # Empty (still set) LOCALVERSION disables both -<short_sha>/KSU suffix and Kbuild's dirty '+'.
  export LOCALVERSION=""
fi

make_flags=(ARCH=arm64 LLVM=1 LLVM_IAS=1 O=out LOCALVERSION="${LOCALVERSION}")
if ! $no_ccache && command -v ccache >/dev/null 2>&1; then
  export CCACHE_BASEDIR="${CCACHE_BASEDIR:-$KDIR}"
  export CCACHE_COMPILERCHECK="${CCACHE_COMPILERCHECK:-content}"
  export CCACHE_NOHASHDIR="${CCACHE_NOHASHDIR:-true}"
  export CCACHE_SLOPPINESS="${CCACHE_SLOPPINESS:-file_macro,time_macros,include_file_mtime,include_file_ctime}"
  export CCACHE_COMPRESS="${CCACHE_COMPRESS:-true}"
  ccache -M "${CCACHE_MAXSIZE:-4G}" >/dev/null 2>&1 || true
  ccache -o compression=true >/dev/null 2>&1 || true
  ccache -o compression_level=6 >/dev/null 2>&1 || true
  make_flags+=(CC="ccache clang")
fi
make_kcflags="-D__ANDROID_COMMON_KERNEL__ -O3"
make_kbuild_ldflags="-O3 --lto-O3"

kernel_tree_cleanup() {
  rm -f "${KDIR}/drivers/kernelsu/.git"
  rm -rf "${KDIR}/drivers/kernelsu" "${KDIR}/out/drivers/kernelsu"
  if git -C "$KDIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git -C "$KDIR" checkout -q -- . 2>/dev/null || true
    git -C "$KDIR" clean -fdq -e out 2>/dev/null || true
  else
    rm -f "${KDIR}/fs/sus"*.c "${KDIR}/include/linux/sus"*.h
  fi
}

if $with_ksu; then
  trap kernel_tree_cleanup EXIT
  mkdir -p "${KDIR}/drivers/kernelsu"
  ln -s "${KERNELSU_REPO}/.git" "${KDIR}/drivers/kernelsu/.git"
  cp -r "${KERNELSU_REPO}/kernel" "${KDIR}/drivers/kernelsu/kernel"
  [ -d "${KERNELSU_REPO}/uapi" ] && cp -r "${KERNELSU_REPO}/uapi" "${KDIR}/drivers/kernelsu/uapi"
  sed -i '/drivers\/most\/Kconfig/asource "drivers\/kernelsu\/kernel\/Kconfig"' "${KDIR}/drivers/Kconfig"
  echo 'obj-y += kernelsu/kernel/' >> "${KDIR}/drivers/Makefile"

  if $with_susfs; then
    cp -a "${SUSFS_REPO}/kernel_patches/fs/." "${KDIR}/fs/"
    cp -a "${SUSFS_REPO}/kernel_patches/include/linux/." "${KDIR}/include/linux/"
    git apply "${SUSFS_REPO}/kernel_patches/50_add_susfs_in_gki-${SUSFS_BRANCH#gki-}.patch"
    if ! grep -q '^config KSU_SUSFS$' "${KDIR}/drivers/kernelsu/kernel/Kconfig"; then
      sed -e 's|a/kernel/|a/drivers/kernelsu/kernel/|g' \
          -e 's|b/kernel/|b/drivers/kernelsu/kernel/|g' \
          "${SUSFS_REPO}/kernel_patches/KernelSU/10_enable_susfs_for_ksu.patch" | git apply
    fi
  fi
fi

if ! $no_mkclean; then
  make "${make_flags[@]}" KCFLAGS="$make_kcflags" KBUILD_LDFLAGS="$make_kbuild_ldflags" mrproper
fi
make "${make_flags[@]}" KCFLAGS="$make_kcflags" KBUILD_LDFLAGS="$make_kbuild_ldflags" "$use_defconfig"

if [ -n "$CUSTOM_LOCALVERSION" ]; then
  "${KDIR}/scripts/config" --file "${KDIR}/out/.config" --set-str LOCALVERSION "$CUSTOM_LOCALVERSION"
fi

if $with_susfs; then
  "${KDIR}/scripts/config" --file "${KDIR}/out/.config" -d UNAME_OVERRIDE
fi

if [ -n "$EXTRA_KCONFIG" ]; then
  python3 "${SCRIPT_DIR}/apply_extra_kconfig.py" \
    --kernel-dir "${KDIR}" \
    --config-file "${KDIR}/out/.config" \
    --spec "${EXTRA_KCONFIG}"
fi

make "${make_flags[@]}" KCFLAGS="$make_kcflags" KBUILD_LDFLAGS="$make_kbuild_ldflags" olddefconfig

if [ -f "${SCRIPT_DIR}/autofix_build.py" ]; then
  kc_heal_env="${KDIR}/out/melt-kconfig-heal.env"
  kc_heal_args=(--kernel-dir "${KDIR}" --config-file "${KDIR}/out/.config" --env-out "${kc_heal_env}")
  if [ -n "${EXTRA_KCONFIG_RECORD}" ]; then
    kc_heal_args+=(--report-out "$(dirname "${EXTRA_KCONFIG_RECORD}")/autofix-report.txt")
  fi
  if $with_ksu; then kc_heal_args+=(--require "KSU=y|m"); fi
  if $with_susfs; then kc_heal_args+=(--require "KSU_SUSFS=y"); fi
  if [ -n "$EXTRA_KCONFIG" ]; then kc_heal_args+=(--extra-kconfig "$EXTRA_KCONFIG"); fi
  rm -f "${kc_heal_env}"
  python3 "${SCRIPT_DIR}/autofix_build.py" heal-kconfig "${kc_heal_args[@]}" || true
  if [ -s "${kc_heal_env}" ]; then
    KCONFIG_HEALED="false"
    # shellcheck disable=SC1090
    source "${kc_heal_env}"
    if [ "${KCONFIG_HEALED}" = "true" ]; then
      make "${make_flags[@]}" KCFLAGS="$make_kcflags" KBUILD_LDFLAGS="$make_kbuild_ldflags" olddefconfig
    fi
  fi
fi

if [ -n "$EXTRA_KCONFIG" ]; then
  verify_args=(--verify --config-file "${KDIR}/out/.config" --spec "${EXTRA_KCONFIG}")
  if [ -n "$EXTRA_KCONFIG_RECORD" ]; then
    verify_args+=(--record "${EXTRA_KCONFIG_RECORD}")
  fi
  python3 "${SCRIPT_DIR}/apply_extra_kconfig.py" "${verify_args[@]}"
fi

if $with_ksu; then
  if ! grep -Eq '^CONFIG_KSU=(y|m)$' "${KDIR}/out/.config"; then
    echo "::error::CONFIG_KSU did not stay enabled in ${KDIR}/out/.config" >&2
    exit 1
  fi
else
  if grep -Eq '^CONFIG_KSU=(y|m)$' "${KDIR}/out/.config"; then
    echo "::error::CONFIG_KSU is enabled in a stock Melt build without --ksu" >&2
    exit 1
  fi
fi

if $with_susfs && ! grep -q '^CONFIG_KSU_SUSFS=y$' "${KDIR}/out/.config"; then
  echo "::error::CONFIG_KSU_SUSFS=y did not stay enabled in ${KDIR}/out/.config" >&2
  exit 1
fi

jobs="${JOBS:-$(nproc --all)}"
if [ -z "${JOBS_FORCE:-}" ] && [ -n "${TOOLCHAIN_MAX_JOBS}" ] && [ "${jobs}" -gt "${TOOLCHAIN_MAX_JOBS}" ]; then
  echo "Capping Melt make jobs from ${jobs} to ${TOOLCHAIN_MAX_JOBS}"
  jobs="${TOOLCHAIN_MAX_JOBS}"
fi

make_prefix=()
command -v ionice >/dev/null 2>&1 && make_prefix+=(ionice -c 2 -n 7)
command -v nice >/dev/null 2>&1 && make_prefix+=(nice -n 5)

melt_make_log="${KDIR}/out/melt-make.log"
run_melt_make() {
  local run_jobs="$1" run_kcflags="$2" append_log="${3:-false}"
  if [ "${append_log}" = "true" ]; then
    (
      echo 500 > /proc/self/oom_score_adj 2>/dev/null || true
      # shellcheck disable=SC2086
      exec "${make_prefix[@]}" make "${make_flags[@]}" KCFLAGS="$run_kcflags" KBUILD_LDFLAGS="$make_kbuild_ldflags" -j"${run_jobs}" $make_target
    ) 2>&1 | tee -a "${melt_make_log}"
  else
    (
      echo 500 > /proc/self/oom_score_adj 2>/dev/null || true
      # shellcheck disable=SC2086
      exec "${make_prefix[@]}" make "${make_flags[@]}" KCFLAGS="$run_kcflags" KBUILD_LDFLAGS="$make_kbuild_ldflags" -j"${run_jobs}" $make_target
    ) 2>&1 | tee "${melt_make_log}"
  fi
}

if ! run_melt_make "${jobs}" "${make_kcflags}" "false"; then
  melt_heal_env="${KDIR}/out/melt-compile-heal.env"
  rm -f "${melt_heal_env}"
  if [ -f "${SCRIPT_DIR}/autofix_build.py" ]; then
    melt_diag_args=(diagnose-compile --log "${melt_make_log}" --current-jobs "${jobs}" --env-out "${melt_heal_env}")
    if [ -n "${EXTRA_KCONFIG_RECORD}" ]; then
      melt_diag_args+=(--report-out "$(dirname "${EXTRA_KCONFIG_RECORD}")/autofix-report.txt")
    fi
    python3 "${SCRIPT_DIR}/autofix_build.py" "${melt_diag_args[@]}" || true
  fi
  if [ -s "${melt_heal_env}" ]; then
    AUTOFIX_SHOULD_RETRY="false"
    AUTOFIX_KCFLAGS=""
    AUTOFIX_CLEAR_CACHE="false"
    AUTOFIX_REDUCE_JOBS="false"
    AUTOFIX_RETRY_JOBS="${jobs}"
    AUTOFIX_REASON=""
    # shellcheck disable=SC1090
    source "${melt_heal_env}"
    if [ "${AUTOFIX_SHOULD_RETRY}" = "true" ]; then
      echo "::warning::Melt compile auto-heal triggered (1x retry): ${AUTOFIX_REASON}"
      if [ "${AUTOFIX_CLEAR_CACHE}" = "true" ]; then
        command -v ccache >/dev/null 2>&1 && ccache -C >/dev/null 2>&1 || true
        rm -rf "${HOME}/.cache/thinlto"
        find "${KDIR}/out" -name '*.o' -delete 2>/dev/null || true
      fi
      retry_jobs="${jobs}"
      if [ "${AUTOFIX_REDUCE_JOBS}" = "true" ] && [[ "${AUTOFIX_RETRY_JOBS}" =~ ^[0-9]+$ ]] && [ "${AUTOFIX_RETRY_JOBS}" -ge 1 ]; then
        retry_jobs="${AUTOFIX_RETRY_JOBS}"
      fi
      retry_kcflags="${make_kcflags}${AUTOFIX_KCFLAGS:+ ${AUTOFIX_KCFLAGS}}"
      run_melt_make "${retry_jobs}" "${retry_kcflags}" "true"
    else
      exit 1
    fi
  else
    exit 1
  fi
fi

IMAGE="${KDIR}/out/arch/arm64/boot/Image"
if [ -f "$IMAGE" ]; then
  out_name="Image"
  if $with_susfs; then out_name="Image_susfs"
  elif $with_ksu; then out_name="Image_ksu"
  fi
  cp -f "$IMAGE" "${OUTPUT_DIR}/${out_name}"
  if [ -f "${KDIR}/out/vmlinux.symvers" ]; then
    cp -f "${KDIR}/out/vmlinux.symvers" "${OUTPUT_DIR}/${out_name}_vmlinux.symvers"
  fi
fi
