#!/usr/bin/env bash
# LKM-only compile script for Xiaomi sm8450 (marble) AOSPA kernel.
# Produces vermagic-matched kernelsu.ko and/or nomount.ko modules.
set -euo pipefail

SECONDS=0
KP_ROOT="$(realpath ../..)"
TC_DIR="${TC_DIR:-$KP_ROOT/clang/${CLANG_DIR:-clang-r596125}}"
PREBUILTS_DIR="$KP_ROOT/prebuilts/kernel-build-tools/linux-x86"
KERNEL_NAME="${KERNEL_NAME:-calcite}"
KMI_PREFIX="${KMI_PREFIX:-}"
MODULES_REPO="sm8450-modules"
DT_REPO="sm8450-devicetrees"

DO_CLEAN=false
NO_LTO=false
ONLY_CONFIG=false
INCLUDE_KSU="${INCLUDE_KSU:-true}"
INCLUDE_NOMOUNT="${INCLUDE_NOMOUNT:-true}"
USE_CCACHE="${USE_CCACHE:-false}"
TARGET=""

while [ $# -gt 0 ]; do
  case "$1" in
    -c | --clean) DO_CLEAN=true ;;
    -n | --no-lto) NO_LTO=true ;;
    -o | --only-config) ONLY_CONFIG=true ;;
    -l | --only-lkm | -m | --only-modules) ;;
    --no-ksu) INCLUDE_KSU=false ;;
    --no-nomount) INCLUDE_NOMOUNT=false ;;
    --ccache) USE_CCACHE=true ;;
    *) TARGET="$1" ;;
  esac
  shift
done

if [ -z "$TARGET" ]; then
  echo "Target (device) not specified!" >&2
  exit 1
fi

if [ ! -f .build.rc ]; then
  echo "Create a .build.rc file here and define SRC_ROOT=<path/to/aospa/source>" >&2
  exit 1
fi
# shellcheck disable=SC1091
source .build.rc
if [ -z "${SRC_ROOT:-}" ]; then
  echo "SRC_ROOT is empty in .build.rc" >&2
  exit 1
fi

KERNEL_DIR="$SRC_ROOT/device/xiaomi/${TARGET}-kernel"
if [ ! -d "$KERNEL_DIR" ]; then
  echo "$KERNEL_DIR does not exist!" >&2
  exit 1
fi

DEFCONFIG="gki_defconfig"
DEFCONFIGS=(
  "vendor/waipio_GKI.config"
  "vendor/xiaomi_GKI.config"
  "vendor/debugfs.config"
)

echo_i() { printf '\n==> %s\n\n' "$1"; }
echo_e() { printf '\nERROR: %s\n\n' "$1" >&2; }

get_trees_rev() {
  local kernel_rev modules_rev dt_rev
  kernel_rev="$(git rev-parse HEAD | cut -c1-10)"
  modules_rev="$(git -C "../${MODULES_REPO}" rev-parse HEAD | cut -c1-8)"
  dt_rev="$(git -C "../${DT_REPO}" rev-parse HEAD | cut -c1-8)"
  printf -- '-%s-m%s-d%s' "$kernel_rev" "$modules_rev" "$dt_rev"
}

EXTRA_KCFLAGS=()
if [[ -f arch/arm64/kvm/Makefile ]] && ! grep -q 'uninitialized-const-pointer' arch/arm64/kvm/Makefile; then
  if [[ -x "${TC_DIR}/bin/clang" ]] && printf '' | "${TC_DIR}/bin/clang" -x c -c - -o /dev/null -Werror=unknown-warning-option -Wno-error=uninitialized-const-pointer >/dev/null 2>&1; then
    EXTRA_KCFLAGS+=("-Wno-error=uninitialized-const-pointer")
  fi
fi

m() {
  local extra_make=()
  if [ "$USE_CCACHE" = "true" ] && command -v ccache >/dev/null 2>&1; then
    extra_make+=(CC="ccache clang")
  fi
  if [ "${#EXTRA_KCFLAGS[@]}" -gt 0 ]; then
    extra_make+=(KCFLAGS="${KCFLAGS:+${KCFLAGS} }${EXTRA_KCFLAGS[*]}")
  fi
  make -j"$(nproc --all)" O=out ARCH=arm64 LLVM=1 LLVM_IAS=1 \
    "${extra_make[@]}" \
    KBUILD_BUILD_USER="${KBUILD_BUILD_USER:-github}" \
    KBUILD_BUILD_HOST="${KBUILD_BUILD_HOST:-ubuntu}" \
    DTC_EXT="$PREBUILTS_DIR/bin/dtc" \
    DTC_OVERLAY_TEST_EXT="$PREBUILTS_DIR/bin/ufdt_apply_overlay" \
    TARGET_PRODUCT="$TARGET" "$@"
}

build_lkm() {
  local required_modules=()
  if [ "$INCLUDE_KSU" = "true" ]; then
    required_modules+=(kernelsu)
  fi
  if [ "$INCLUDE_NOMOUNT" = "true" ]; then
    required_modules+=(nomount)
  fi
  if [ "${#required_modules[@]}" -eq 0 ]; then
    echo_e "Neither KernelSU nor NoMount is enabled; nothing to build!"
    exit 1
  fi

  echo_i "Building kernel modules..."
  m modules
  rm -rf out/modules out/*.ko
  m INSTALL_MOD_PATH=modules INSTALL_MOD_STRIP=1 modules_install

  local modules_out ko_path name
  modules_out="$(find out/modules/lib/modules -mindepth 1 -maxdepth 1 -type d | head -n1)"
  if [ -z "$modules_out" ]; then
    echo_e "Installed modules directory not found under out/modules/lib/modules!"
    exit 1
  fi

  for name in "${required_modules[@]}"; do
    ko_path="$(find "$modules_out" -name "${name}.ko" -print -quit)"
    if [ -n "$ko_path" ]; then
      mv "$ko_path" out/
      echo_i "Copied to out/${name}.ko"
    else
      echo_e "Required module ${name}.ko was not produced; aborting build."
      exit 1
    fi
  done

  for name in "${required_modules[@]}"; do
    if [ ! -s "out/${name}.ko" ]; then
      echo_e "Required output out/${name}.ko is missing or empty!"
      exit 1
    fi
    echo_i "Validated out/${name}.ko"
  done
}

export PATH="${TC_DIR}/bin:${PREBUILTS_DIR}/bin:${PATH}"

if [ "$DO_CLEAN" = "true" ]; then
  rm -rf out
  echo_i "Cleaned output directory."
fi

mkdir -p out

echo_i "Generating config..."
m "$DEFCONFIG"
m ./scripts/kconfig/merge_config.sh "${DEFCONFIGS[@]}" "vendor/${TARGET}_GKI.config"

local_prefix="${KMI_PREFIX:+${KMI_PREFIX}-}${KERNEL_NAME}"
local_version="-${local_prefix}$(get_trees_rev)"
scripts/config --file out/.config \
  --set-str LOCALVERSION "$local_version" \
  -d LOCALVERSION_AUTO

if [ "$INCLUDE_KSU" = "true" ]; then
  scripts/config --file out/.config -m CONFIG_KSU
else
  scripts/config --file out/.config -d CONFIG_KSU
fi

if [ "$INCLUDE_NOMOUNT" = "true" ]; then
  scripts/config --file out/.config -m CONFIG_NOMOUNT
else
  scripts/config --file out/.config -d CONFIG_NOMOUNT
fi

if [ "$NO_LTO" = "true" ]; then
  scripts/config --file out/.config \
    --set-str LOCALVERSION "-${local_prefix}-nolto$(get_trees_rev)" \
    -d LTO_CLANG_FULL -e LTO_NONE
  echo_i "Disabled LTO!"
fi

m olddefconfig

if [ "$ONLY_CONFIG" = "true" ]; then
  exit 0
fi

build_lkm

echo_i "Completed in $((SECONDS / 60)) minute(s) and $((SECONDS % 60)) second(s)."
