#!/usr/bin/env bash
# Stage runner for .github/workflows/build-pzqqt.yml (Bouquet & Melt).
# Usage: bash scripts/pzqqt_ci.sh <stage>
# Stages: resolve | prepare-tools | prepare-kernel | build-stock | build-ksu | build-susfs | record-stats | package
set -euo pipefail

stage="${1:-}"
[[ -n "${stage}" ]] || { echo "::error::usage: pzqqt_ci.sh <stage>" >&2; exit 1; }

trim_ws() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "${s}"
}

clone_ksu_repo() {
  local repo="$1" ref="$2" dest="$3"
  rm -rf "${dest}"
  if ! git clone --single-branch --branch "${ref}" "https://github.com/${repo}.git" "${dest}"; then
    git clone "https://github.com/${repo}.git" "${dest}"
    git -C "${dest}" checkout "${ref}"
  fi
}

extract_ksu_version() {
  local log_file="$1" ksu_repo="${2:-}" version=""
  if [[ -f "${log_file}" ]]; then
    version="$(grep -m1 -E '^-- .*SU[^:]* version( code)?: [0-9]+' "${log_file}" 2>/dev/null \
      | sed -E 's/^-- .*SU[^:]* version( code)?: ([0-9]+).*/\2/' || true)"
  fi
  if [[ ! "${version}" =~ ^[0-9]+$ && -n "${ksu_repo}" && -d "${ksu_repo}/.git" ]]; then
    if [[ -f "${ksu_repo}/.git/shallow" ]]; then
      git -C "${ksu_repo}" fetch --unshallow -q 2>/dev/null || true
    fi
    local git_count=""
    git_count="$(git -C "${ksu_repo}" rev-list --count HEAD 2>/dev/null || true)"
    if [[ "${git_count}" =~ ^[0-9]+$ && "${git_count}" -gt 1 ]]; then
      version="$((30000 + git_count))"
    fi
  fi
  printf '%s' "${version}"
}

configure_bouquet_defconfig() {
  if [[ -n "${CUSTOM_LOCALVERSION:-}" ]]; then
    pzqqt-kernel/scripts/config \
      --file pzqqt-kernel/arch/arm64/configs/marble_defconfig \
      --set-str LOCALVERSION "${CUSTOM_LOCALVERSION}"
  fi
  if [[ -n "${EXTRA_KCONFIG:-}" ]]; then
    python3 scripts/apply_extra_kconfig.py \
      --kernel-dir pzqqt-kernel \
      --config-file pzqqt-kernel/arch/arm64/configs/marble_defconfig \
      --spec "${EXTRA_KCONFIG}"
  fi
  if [[ -f pzqqt-kernel/build_bouquet.sh ]]; then
    # Preserve workflow KBUILD_BUILD_USER/HOST overrides and prevent the EXIT trap
    # from masking failed KSU/SUSFS compile exit codes with git checkout's 0.
    sed -i -E \
      -e 's/export KBUILD_BUILD_HOST="([^"$]+)"/export KBUILD_BUILD_HOST="${KBUILD_BUILD_HOST:-\1}"/' \
      -e 's/export KBUILD_BUILD_USER="([^"$]+)"/export KBUILD_BUILD_USER="${KBUILD_BUILD_USER:-\1}"/' \
      -e 's/trap "kernel_tree_cleanup; exit"/trap '\''rc=$?; kernel_tree_cleanup; exit "$rc"'\''/' \
      pzqqt-kernel/build_bouquet.sh
    if [[ -n "${TOOLCHAIN_MAX_JOBS:-}" && "${TOOLCHAIN_MAX_JOBS}" =~ ^[0-9]+$ ]]; then
      local bouquet_jobs
      bouquet_jobs="$(nproc --all)"
      if (( bouquet_jobs > TOOLCHAIN_MAX_JOBS )); then
        bouquet_jobs="${TOOLCHAIN_MAX_JOBS}"
      fi
      sed -i -E "s/-j\\$\\(nproc --all\\)/-j${bouquet_jobs}/g" pzqqt-kernel/build_bouquet.sh
    fi
    if [[ "${USE_UNAME_HASH:-true}" != "true" ]]; then
      sed -i -E 's/export LOCALVERSION=.*/export LOCALVERSION=""/' pzqqt-kernel/build_bouquet.sh
    fi
  fi
}

stage_resolve() {
  local variant="${INPUT_VARIANT}"
  local melt_release_zip_url melt_ak3_mode="" default_kernel_ref ak3_repo default_ak3_ref variant_label melt_choice var_melt_url var_melt_lc
  melt_release_zip_url="$(trim_ws "${INPUT_MELT_RELEASE_ZIP_URL:-}")"
  var_melt_url="$(trim_ws "${VAR_MELT_RELEASE_ZIP_URL:-}")"
  var_melt_lc="${var_melt_url,,}"

  case "${variant}" in
    bouquet)
      default_kernel_ref="bouquet_ci"
      ak3_repo="Pzqqt/AnyKernel3"
      default_ak3_ref="Marble-Bouquet"
      variant_label="Bouquet"
      melt_choice="${melt_release_zip_url,,}"
      if [[ -n "${melt_release_zip_url}" && "${melt_choice}" != "auto" && "${melt_choice}" != "none" && "${melt_choice}" != "off" && "${melt_choice}" != "osm0sis" ]]; then
        echo "::warning::melt_release_zip_url is only used when variant=melt; ignoring it for bouquet."
      fi
      melt_release_zip_url=""
      ;;
    melt)
      default_kernel_ref="melt-rebase-4LazyGoogle"
      variant_label="Melt"
      melt_choice="${melt_release_zip_url,,}"
      if [[ "${melt_choice}" == "none" || "${melt_choice}" == "off" || "${melt_choice}" == "osm0sis" ]]; then
        melt_release_zip_url=""
      elif [[ -z "${melt_release_zip_url}" || "${melt_choice}" == "auto" ]]; then
        if [[ -n "${var_melt_url}" && "${var_melt_lc}" != "auto" ]]; then
          if [[ "${var_melt_lc}" == "none" || "${var_melt_lc}" == "off" || "${var_melt_lc}" == "osm0sis" ]]; then
            melt_release_zip_url=""
          else
            melt_release_zip_url="$(python3 scripts/prepare_marble_melt.py --resolve-url "${var_melt_url}")"
          fi
        else
          melt_release_zip_url="$(python3 scripts/prepare_marble_melt.py \
            --resolve-url auto \
            --repo "${GITHUB_REPOSITORY}" \
            --repo "Pzqqt/android_kernel_xiaomi_marble" \
            --seed-tag melt-seed \
            --allow-missing)"
        fi
      else
        melt_release_zip_url="$(python3 scripts/prepare_marble_melt.py --resolve-url "${melt_release_zip_url}")"
      fi
      if [[ -n "${melt_release_zip_url}" ]]; then
        ak3_repo="Pzqqt/AnyKernel3"
        default_ak3_ref="Marble-Melt"
        melt_ak3_mode="marble-melt"
      else
        ak3_repo="osm0sis/AnyKernel3"
        default_ak3_ref="master"
        melt_ak3_mode="osm0sis-menu"
      fi
      ;;
    *)
      echo "::error::Unsupported variant '${variant}' (expected bouquet or melt)" >&2
      exit 1
      ;;
  esac

  local kernel_ref ak3_ref kernel_name extra_kconfig ksu_repo custom_localversion=""
  kernel_ref="$(trim_ws "${INPUT_KERNEL_REF:-}")"
  ak3_ref="$(trim_ws "${INPUT_AK3_REF:-}")"
  kernel_name="$(trim_ws "${INPUT_KERNEL_NAME:-}")"
  extra_kconfig="$(python3 scripts/apply_extra_kconfig.py --validate-only --spec "${INPUT_EXTRA_KCONFIG:-}")"
  ksu_repo="$(trim_ws "${INPUT_KSU_REPO:-}")"

  kernel_ref="${kernel_ref:-${default_kernel_ref}}"
  ak3_ref="${ak3_ref:-${default_ak3_ref}}"

  if [[ ! "${ksu_repo}" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]]; then
    echo "::error::Invalid ksu_repo '${ksu_repo}'; expected owner/repo" >&2
    exit 1
  fi

  if [[ -n "${kernel_name}" ]]; then
    if [[ ! "${kernel_name}" =~ ^[A-Za-z0-9._+-]{1,48}$ ]]; then
      echo "::error::Invalid kernel_name '${kernel_name}'; use 1-48 chars from letters, digits, dot, underscore, plus, or dash" >&2
      exit 1
    fi
    if [[ "${kernel_name}" != -* ]]; then
      custom_localversion="-${kernel_name}"
    else
      custom_localversion="${kernel_name}"
    fi
  fi

  {
    echo "variant=${variant}"
    echo "variant_label=${variant_label}"
    echo "kernel_ref=${kernel_ref}"
    echo "ak3_repo=${ak3_repo}"
    echo "ak3_ref=${ak3_ref}"
    echo "melt_ak3_mode=${melt_ak3_mode}"
    echo "melt_release_zip_url=${melt_release_zip_url}"
    echo "ksu_repo=${ksu_repo}"
    echo "custom_localversion=${custom_localversion}"
    echo "extra_kconfig=${extra_kconfig}"
  } >> "${GITHUB_OUTPUT}"

  {
    echo "VARIANT=${variant}"
    echo "VARIANT_LABEL=${variant_label}"
    echo "KERNEL_REF=${kernel_ref}"
    echo "AK3_REPO=${ak3_repo}"
    echo "AK3_REF=${ak3_ref}"
    echo "MELT_AK3_MODE=${melt_ak3_mode}"
    echo "MELT_RELEASE_ZIP_URL=${melt_release_zip_url}"
    echo "KSU_REPO=${ksu_repo}"
    echo "CUSTOM_LOCALVERSION=${custom_localversion}"
    echo "EXTRA_KCONFIG=${extra_kconfig}"
  } >> "${GITHUB_ENV}"

  python3 - <<'PY'
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
import plan

toolchains = json.loads(Path("config/toolchains.json").read_text(encoding="utf-8"))
runner = json.loads(Path("config/runner.json").read_text(encoding="utf-8"))
patches = json.loads(Path("config/patch.json").read_text(encoding="utf-8"))

tc_name = (os.environ.get("INPUT_TOOLCHAIN") or "llvm-slim-23.1.7").strip()
if tc_name not in toolchains:
    raise SystemExit(f"Unknown toolchain '{tc_name}'; expected one of {', '.join(toolchains)}")
tc = toolchains[tc_name]
tc_cache_id = plan.toolchain_cache_id(tc)

hdiff = runner["hdiffpatch"]
hdiff_ver = hdiff["version"]
hdiff_url = f"https://github.com/sisong/HDiffPatch/releases/download/{hdiff_ver}/hdiffpatch_{hdiff_ver}_bin_linux64.zip"
hdiff_sha256 = hdiff["sha256"]

susfs_choice = os.environ.get("INPUT_SUSFS", "latest").strip().lower()
susfs_ref_override = os.environ.get("INPUT_SUSFS_REF", "").strip()
ksu_repo = os.environ.get("INPUT_KSU_REPO", "").strip()
ksu_ref = os.environ.get("INPUT_KSU_REF", "main").strip() or "main"

susfs_spec = patches["susfs"]
susfs_repo = susfs_spec["repo"]
susfs_branch = "gki-android12-5.10"
susfs_enabled = susfs_choice not in {"", "none", "off", "false", "0"}
susfs_ref = ""
susfs_ksu_ref = ""

if susfs_enabled:
    channels = susfs_spec["channels"]
    if susfs_choice not in channels:
        raise SystemExit(f"Unknown susfs choice '{susfs_choice}'; expected none or {', '.join(channels)}")
    ch = channels[susfs_choice]
    susfs_branch = ch.get("branch") or susfs_branch
    ch_susfs_ref = ch.get("refs", {}).get(susfs_branch) or ch.get("ref", "")
    susfs_ref = susfs_ref_override or ch_susfs_ref
    pinned_ksu = ch.get("ksu_refs", {}).get(susfs_branch) or ch.get("ksu_ref", "")
    if pinned_ksu and ksu_repo.lower() == "tiann/kernelsu" and (
        (not susfs_ref_override and ksu_ref == "main")
        or (bool(susfs_ref_override) and bool(ch_susfs_ref) and susfs_ref == ch_susfs_ref)
    ):
        susfs_ksu_ref = pinned_ksu

values = {
    "toolchain": tc_name,
    "toolchain_id": tc_cache_id,
    "toolchain_url": tc.get("url", ""),
    "toolchain_sha256": tc.get("sha256", ""),
    "toolchain_git": tc.get("git", ""),
    "toolchain_git_branch": tc.get("branch", ""),
    "toolchain_git_dir": tc.get("dir", ""),
    "toolchain_max_jobs": str(tc.get("max_jobs", "")),
    "hdiff_url": hdiff_url,
    "hdiff_sha256": hdiff_sha256,
    "susfs_enabled": "true" if susfs_enabled else "false",
    "susfs_channel": susfs_choice,
    "susfs_repo": susfs_repo,
    "susfs_branch": susfs_branch,
    "susfs_ref": susfs_ref,
    "susfs_ksu_ref": susfs_ksu_ref,
}
with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
    for k, v in values.items():
        fh.write(f"{k}={v}\n")
with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as fh:
    for k, v in values.items():
        fh.write(f"{k.upper()}={v}\n")
PY
}

stage_prepare_tools() {
  mkdir -p "${HOME}/.local/bin" "${HOME}/build_toolchain" "${DIST_DIR}" release toolchains
  local tc_dir="${GITHUB_WORKSPACE}/toolchains/${TOOLCHAIN}"
  if [[ ! -x "${tc_dir}/bin/clang" ]]; then
    rm -rf "${tc_dir}"
    if [[ -n "${TOOLCHAIN_GIT:-}" ]]; then
      local git_tmp="${RUNNER_TEMP:-/tmp}/tc-git"
      rm -rf "${git_tmp}"
      git clone -n --depth=1 --filter=tree:0 -b "${TOOLCHAIN_GIT_BRANCH}" --single-branch "${TOOLCHAIN_GIT}" "${git_tmp}"
      git -C "${git_tmp}" sparse-checkout init --cone
      git -C "${git_tmp}" sparse-checkout set "${TOOLCHAIN_GIT_DIR}"
      git -C "${git_tmp}" checkout -q
      [[ -x "${git_tmp}/${TOOLCHAIN_GIT_DIR}/bin/clang" ]] || { echo "::error::No bin/clang in ${TOOLCHAIN_GIT_DIR}" >&2; exit 1; }
      mv "${git_tmp}/${TOOLCHAIN_GIT_DIR}" "${tc_dir}"
      rm -rf "${git_tmp}"
    else
      local tc_archive="${RUNNER_TEMP:-/tmp}/toolchain.archive"
      local tc_extract="${RUNNER_TEMP:-/tmp}/toolchain-extract"
      local clang_bin
      rm -rf "${tc_archive}" "${tc_extract}"
      aria2c -x 4 -s 4 -d "$(dirname "${tc_archive}")" -o "$(basename "${tc_archive}")" "${TOOLCHAIN_URL}"
      echo "${TOOLCHAIN_SHA256}  ${tc_archive}" | sha256sum -c -
      mkdir -p "${tc_extract}"
      python3 scripts/safe_extract.py "${tc_archive}" "${tc_extract}"
      rm -f "${tc_archive}"
      clang_bin="$(find "${tc_extract}" -maxdepth 4 \( -type f -o -type l \) -path '*/bin/clang' -print -quit)"
      [[ -n "${clang_bin}" ]] || { echo "::error::No bin/clang in extracted ${TOOLCHAIN}" >&2; exit 1; }
      mv "$(dirname "$(dirname "${clang_bin}")")" "${tc_dir}"
      rm -rf "${tc_extract}"
    fi
  fi
  "${tc_dir}/bin/clang" --version > release/toolchain-version.txt
  head -n 2 release/toolchain-version.txt
  # Upstream build_bouquet.sh expects ~/build_toolchain/llvm-23.1.7-x86_64/bin
  rm -rf "${HOME}/build_toolchain/llvm-23.1.7-x86_64"
  ln -s "${tc_dir}" "${HOME}/build_toolchain/llvm-23.1.7-x86_64"

  local hdiff_zip="${RUNNER_TEMP:-/tmp}/hdiffpatch.zip"
  curl -fL --retry 3 --retry-all-errors -o "${hdiff_zip}" "${HDIFF_URL}"
  python3 scripts/fetch_hdiffpatch.py "${hdiff_zip}" "${HOME}/.local/bin" \
    --sha256 "${HDIFF_SHA256}"
  rm -f "${hdiff_zip}"
  echo "${HOME}/.local/bin" >> "${GITHUB_PATH}"
}

stage_prepare_kernel() {
  echo "BUILD_START_EPOCH=$(date +%s)" >> "${GITHUB_ENV}"
  git -C pzqqt-kernel rev-parse HEAD > release/kernel-commit.txt
  git -C pzqqt-kernel log --no-merges -n 8 --pretty=format:'%h %s' > release/kernel-changelog.txt 2>/dev/null || true
  [[ -s release/kernel-changelog.txt ]] || git -C pzqqt-kernel log -n 8 --pretty=format:'%h %s' > release/kernel-changelog.txt 2>/dev/null || true
  echo "SHORT_SHA=$(git -C pzqqt-kernel rev-parse --short=12 HEAD)" >> "${GITHUB_ENV}"
  echo "BUILD_DATE=$(date -u +'%Y%m%d')" >> "${GITHUB_ENV}"
  python3 scripts/apply_custom_patches.py \
    --kernel-dir pzqqt-kernel \
    --patches-dir patches \
    --source "${VARIANT}" \
    --record release/custom-patches.txt
  if [[ "${VARIANT}" == "bouquet" ]]; then
    configure_bouquet_defconfig
    if [[ -n "${CUSTOM_LOCALVERSION:-}" ]]; then
      echo "Applied custom Bouquet CONFIG_LOCALVERSION=${CUSTOM_LOCALVERSION}"
    fi
  fi
}

stage_build_stock() {
  local build_log="${RUNNER_TEMP:-/tmp}/pzqqt-build.log"
  if [[ "${VARIANT}" == "bouquet" ]]; then
    local -a ccache_flag=()
    [[ "${INPUT_CCACHE}" == "true" ]] || ccache_flag+=(--noccache)
    (
      cd pzqqt-kernel
      bash ./build_bouquet.sh "${ccache_flag[@]}"
    ) 2>&1 | tee -a "${build_log}"
    if [[ -n "${EXTRA_KCONFIG:-}" && -f pzqqt-kernel/out/.config ]]; then
      python3 scripts/apply_extra_kconfig.py \
        --verify \
        --config-file pzqqt-kernel/out/.config \
        --spec "${EXTRA_KCONFIG}" \
        --record release/extra-kconfig-status.txt
    fi
    cp -a "${HOME}/Bouquet_marble_out/." "${DIST_DIR}/"
  else
    KDIR="${GITHUB_WORKSPACE}/pzqqt-kernel" \
    OUTPUT_DIR="${DIST_DIR}" \
    CLANG_PATH="${GITHUB_WORKSPACE}/toolchains/${TOOLCHAIN}/bin" \
    TOOLCHAIN_MAX_JOBS="${TOOLCHAIN_MAX_JOBS}" \
    USE_CCACHE="${INPUT_CCACHE}" \
    USE_UNAME_HASH="${USE_UNAME_HASH:-true}" \
    CUSTOM_LOCALVERSION="${CUSTOM_LOCALVERSION}" \
    EXTRA_KCONFIG="${EXTRA_KCONFIG}" \
    EXTRA_KCONFIG_RECORD="${GITHUB_WORKSPACE}/release/extra-kconfig-status.txt" \
    bash scripts/build_melt.sh -- Image 2>&1 | tee -a "${build_log}"
  fi
}

stage_build_ksu() {
  local build_log="${RUNNER_TEMP:-/tmp}/pzqqt-build.log"
  local ksu_log="${RUNNER_TEMP:-/tmp}/pzqqt-ksu.log"
  rm -f "${ksu_log}"
  python3 scripts/apply_custom_patches.py \
    --kernel-dir pzqqt-kernel \
    --patches-dir patches \
    --source "${VARIANT}"
  clone_ksu_repo "${KSU_REPO}" "${INPUT_KSU_REF}" "${HOME}/KernelSU"
  git -C "${HOME}/KernelSU" rev-parse HEAD > release/manager-commit.txt
  if [[ "${VARIANT}" == "bouquet" ]]; then
    configure_bouquet_defconfig
    local -a ccache_flag=()
    [[ "${INPUT_CCACHE}" == "true" ]] || ccache_flag+=(--noccache)
    (
      cd pzqqt-kernel
      bash ./build_bouquet.sh --noclean --ksu "${ccache_flag[@]}" -- Image
    ) 2>&1 | tee -a "${build_log}" "${ksu_log}"
    grep -Eq '^CONFIG_KSU=(y|m)$' pzqqt-kernel/out/.config || { echo "::error::CONFIG_KSU did not stay enabled for Bouquet" >&2; exit 1; }
    cp -f "${HOME}/Bouquet_marble_out"/Image_ksu* "${DIST_DIR}/"
  else
    KDIR="${GITHUB_WORKSPACE}/pzqqt-kernel" \
    OUTPUT_DIR="${DIST_DIR}" \
    CLANG_PATH="${GITHUB_WORKSPACE}/toolchains/${TOOLCHAIN}/bin" \
    TOOLCHAIN_MAX_JOBS="${TOOLCHAIN_MAX_JOBS}" \
    KERNELSU_REPO="${HOME}/KernelSU" \
    USE_CCACHE="${INPUT_CCACHE}" \
    USE_UNAME_HASH="${USE_UNAME_HASH:-true}" \
    CUSTOM_LOCALVERSION="${CUSTOM_LOCALVERSION}" \
    EXTRA_KCONFIG="${EXTRA_KCONFIG}" \
    bash scripts/build_melt.sh --noclean --ksu -- Image 2>&1 | tee -a "${build_log}" "${ksu_log}"
  fi
  local ksu_ver
  ksu_ver="$(extract_ksu_version "${ksu_log}" "${HOME}/KernelSU")"
  if [[ "${ksu_ver}" =~ ^[0-9]+$ ]]; then
    printf '%s\n' "${ksu_ver}" > release/manager-version.txt
  fi
  if [[ -f pzqqt-kernel/out/.config ]]; then
    cp -f pzqqt-kernel/out/.config "${RUNNER_TEMP:-/tmp}/pzqqt-ksu.config"
  fi
}

stage_build_susfs() {
  local build_log="${RUNNER_TEMP:-/tmp}/pzqqt-build.log"
  local susfs_log="${RUNNER_TEMP:-/tmp}/pzqqt-susfs.log"
  local susfs_meta_dir="${RUNNER_TEMP:-/tmp}/pzqqt-susfs-meta"
  rm -f "${susfs_log}"
  python3 scripts/apply_custom_patches.py \
    --kernel-dir pzqqt-kernel \
    --patches-dir patches \
    --source "${VARIANT}"
  rm -rf "${susfs_meta_dir}"
  mkdir -p "${susfs_meta_dir}"
  if [[ -n "${SUSFS_KSU_REF:-}" ]]; then
    echo "Pinning official KernelSU for SUSFS (${SUSFS_CHANNEL}) to ${SUSFS_KSU_REF}"
    clone_ksu_repo "${KSU_REPO}" "${SUSFS_KSU_REF}" "${HOME}/KernelSU"
    git -C "${HOME}/KernelSU" rev-parse HEAD > "${susfs_meta_dir}/manager-susfs-commit.txt"
  fi
  rm -rf "${HOME}/susfs4ksu"
  if [[ -n "${SUSFS_REF:-}" ]]; then
    git clone -b "${SUSFS_BRANCH}" "${SUSFS_REPO}" "${HOME}/susfs4ksu"
    git -C "${HOME}/susfs4ksu" checkout "${SUSFS_REF}"
  else
    git clone --depth=12 -b "${SUSFS_BRANCH}" "${SUSFS_REPO}" "${HOME}/susfs4ksu"
  fi
  local pre_ksu_sha="" post_ksu_sha="" ksu_susfs_synced=false
  pre_ksu_sha="$(git -C "${HOME}/KernelSU" rev-parse HEAD 2>/dev/null || true)"
  if [[ "${INPUT_SUSFS_COMPAT}" == "true" ]]; then
    local -a autofix_args=(
      --kernel-dir pzqqt-kernel
      --susfs-dir "${HOME}/susfs4ksu"
      --susfs-branch "${SUSFS_BRANCH}"
      --manager-dir "${HOME}/KernelSU"
      --manager-repo "${KSU_REPO}"
      --patch-config config/patch.json
      --strict-git-apply
      --diff-out release/susfs-autofix.diff
      --report-out release/autofix-report.txt
    )
    if grep -q '^config KSU_SUSFS$' "${HOME}/KernelSU/kernel/Kconfig" 2>/dev/null; then
      autofix_args+=(--skip-manager-patch)
    fi
    if grep -q 'susfs\.o' pzqqt-kernel/fs/Makefile 2>/dev/null; then
      autofix_args+=(--skip-kernel-patch)
    fi
    if [[ "${KSU_REPO,,}" == "tiann/kernelsu" && -z "${SUSFS_KSU_REF:-}" && ( -z "${INPUT_KSU_REF:-}" || "${INPUT_KSU_REF}" == "main" ) ]]; then
      autofix_args+=(--allow-ksu-sync)
    fi
    if [[ -z "${SUSFS_REF:-}" ]]; then
      autofix_args+=(--allow-susfs-rollback)
    fi
    python3 scripts/susfs_autofix.py "${autofix_args[@]}" \
      || echo "::warning::SUSFS auto-fix did not resolve all hunks; continuing to let the build script attempt patching"
  fi
  git -C "${HOME}/susfs4ksu" rev-parse HEAD > "${susfs_meta_dir}/susfs-commit.txt"
  if [[ -f "${HOME}/susfs4ksu/kernel_patches/include/linux/susfs.h" ]]; then
    grep -m1 'SUSFS_VERSION' "${HOME}/susfs4ksu/kernel_patches/include/linux/susfs.h" > "${susfs_meta_dir}/susfs-version.txt" || true
  fi
  post_ksu_sha="$(git -C "${HOME}/KernelSU" rev-parse HEAD 2>/dev/null || true)"
  if [[ -n "${post_ksu_sha}" && "${post_ksu_sha}" != "${pre_ksu_sha}" ]]; then
    printf '%s\n' "${post_ksu_sha}" > "${susfs_meta_dir}/manager-susfs-commit.txt"
    ksu_susfs_synced=true
  fi
  if [[ "${VARIANT}" == "bouquet" ]]; then
    configure_bouquet_defconfig
    local -a ccache_flag=()
    [[ "${INPUT_CCACHE}" == "true" ]] || ccache_flag+=(--noccache)
    (
      cd pzqqt-kernel
      bash ./build_bouquet.sh --susfs "${ccache_flag[@]}" -- Image
    ) 2>&1 | tee -a "${build_log}" "${susfs_log}"
    grep -q '^CONFIG_KSU_SUSFS=y$' pzqqt-kernel/out/.config || { echo "::error::CONFIG_KSU_SUSFS=y did not stay enabled for Bouquet" >&2; exit 1; }
    cp -f "${HOME}/Bouquet_marble_out"/Image_susfs* "${DIST_DIR}/"
  else
    KDIR="${GITHUB_WORKSPACE}/pzqqt-kernel" \
    OUTPUT_DIR="${DIST_DIR}" \
    CLANG_PATH="${GITHUB_WORKSPACE}/toolchains/${TOOLCHAIN}/bin" \
    TOOLCHAIN_MAX_JOBS="${TOOLCHAIN_MAX_JOBS}" \
    KERNELSU_REPO="${HOME}/KernelSU" \
    SUSFS_REPO="${HOME}/susfs4ksu" \
    SUSFS_BRANCH="${SUSFS_BRANCH}" \
    USE_CCACHE="${INPUT_CCACHE}" \
    USE_UNAME_HASH="${USE_UNAME_HASH:-true}" \
    CUSTOM_LOCALVERSION="${CUSTOM_LOCALVERSION}" \
    EXTRA_KCONFIG="${EXTRA_KCONFIG}" \
    bash scripts/build_melt.sh --noclean --susfs -- Image 2>&1 | tee -a "${build_log}" "${susfs_log}"
  fi
  local susfs_ksu_ver
  susfs_ksu_ver="$(extract_ksu_version "${susfs_log}" "${HOME}/KernelSU")"
  if [[ "${susfs_ksu_ver}" =~ ^[0-9]+$ ]]; then
    if [[ -n "${SUSFS_KSU_REF:-}" || "${ksu_susfs_synced}" == "true" ]]; then
      printf '%s\n' "${susfs_ksu_ver}" > "${susfs_meta_dir}/manager-susfs-version.txt"
    elif [[ ! -s release/manager-version.txt ]]; then
      printf '%s\n' "${susfs_ksu_ver}" > release/manager-version.txt
    fi
  fi
  # Only publish SUSFS metadata into release/ once Image_susfs succeeded so
  # susfs_continue_on_error=true never reports SUSFS in Telegram when it failed.
  if [[ -s "${DIST_DIR}/Image_susfs" ]]; then
    cp -f "${susfs_meta_dir}/"*.txt release/ 2>/dev/null || true
  fi
}

stage_record_stats() {
  # If SUSFS failed under susfs_continue_on_error=true, restore the last good KSU .config
  # so kernel-audit.json never falsely reports CONFIG_KSU_SUSFS=y.
  if [[ ! -s "${DIST_DIR}/Image_susfs" && -f "${RUNNER_TEMP:-/tmp}/pzqqt-ksu.config" ]]; then
    mkdir -p pzqqt-kernel/out
    cp -f "${RUNNER_TEMP:-/tmp}/pzqqt-ksu.config" pzqqt-kernel/out/.config
  fi
  local -a stats_args=(--output release/build-stats.json --start-epoch "${BUILD_START_EPOCH:-0}")
  if [[ "${INPUT_CCACHE}" == "true" ]]; then
    local ccache_file="${RUNNER_TEMP:-/tmp}/ccache-stats.txt"
    ccache --show-stats | tee "${ccache_file}" || true
    stats_args+=(--ccache-stats-file "${ccache_file}")
  fi
  python3 scripts/record_build_stats.py "${stats_args[@]}" || true

  local -a audit_args=(--output release/kernel-audit.json)
  [[ -f pzqqt-kernel/out/.config ]] && audit_args+=(--config-file pzqqt-kernel/out/.config)
  [[ -f "${DIST_DIR}/Image" ]] && audit_args+=(--image "${DIST_DIR}/Image")
  local mdir
  for mdir in "${DIST_DIR}/vendor_boot_modules" "${DIST_DIR}/vendor_dlkm_modules" "${DIST_DIR}/alt_kernel_modules"; do
    [[ -d "${mdir}" ]] && audit_args+=(--modules-dir "${mdir}")
  done
  [[ -d "${DIST_DIR}/devicetree" ]] && audit_args+=(--dtbs-dir "${DIST_DIR}/devicetree")
  python3 scripts/audit_kernel.py "${audit_args[@]}" || true
}

make_melt_diff() {
  local name="$1" target="$2" want="$3"
  local out="pzqqt-ak3/bs_patches/${name}.p"
  local check="${RUNNER_TEMP:-/tmp}/melt-diff-check.bin"
  hdiffz -m-1 -SD -c-zstd-21-24 -d -f "${DIST_DIR}/Image" "${target}" "${out}" >/dev/null
  hpatchz -f "${DIST_DIR}/Image" "${out}" "${check}" >/dev/null
  [[ "$(sha1sum "${check}" | awk '{print $1}')" == "${want}" ]] || {
    echo "::error::${name}.p failed hpatchz round-trip SHA-1 verification" >&2
    exit 1
  }
  rm -f "${check}"
  echo "Packed ${name}.p ($(stat -c%s "${out}") bytes)"
}

stage_package() {
  git -C pzqqt-ak3 rev-parse HEAD > release/anykernel-commit.txt 2>/dev/null || true
  gzip -cdf "${DIST_DIR}/Image" 2>/dev/null | grep -a -m1 -o 'Linux version [0-9][[:print:]]*' > release/proc-version.txt || true
  awk 'NR==1 {print $3}' release/proc-version.txt > release/kernel-release.txt || true
  if [[ ! -s "${DIST_DIR}/Image_susfs" ]]; then
    rm -f release/susfs-commit.txt release/susfs-version.txt release/manager-susfs-commit.txt release/manager-susfs-version.txt
  fi

  local build_ver="ci-${BUILD_DATE}-${SHORT_SHA}"
  local zip_name listing required

  if [[ "${VARIANT}" == "bouquet" ]]; then
    (
      cd pzqqt-ak3
      rm -f ./Image*
      cp -f "${DIST_DIR}/devicetree/ukee.dtb" ./_dtb/dtb
      cp -f "${DIST_DIR}/devicetree/dtbo.img" ./_dtb/dtbo.img
      if compgen -G "${DIST_DIR}/alt_kernel_modules/*" >/dev/null; then
        cp -f "${DIST_DIR}/alt_kernel_modules/"* ./_modules_hyperos/_alt/
      fi
      cp -f "${DIST_DIR}/vendor_boot_modules/"* ./_modules_hyperos/_vendor_boot_modules/
      cp -f "${DIST_DIR}/vendor_dlkm_modules/"* ./_modules_hyperos/_vendor_dlkm_modules/
      cp -f "${DIST_DIR}/Image"* ./
      python3 ./make_package.py "${build_ver}"
    )
    zip_name="Bouquet-Kernel-${build_ver}.zip"
    if [[ ! -s "pzqqt-ak3/${zip_name}" && -s "pzqqt-ak3/Bouquet-Kernel-${build_ver}-multi.zip" ]]; then
      mv -f "pzqqt-ak3/Bouquet-Kernel-${build_ver}-multi.zip" "pzqqt-ak3/${zip_name}"
    fi
    python3 scripts/verify_ak3_zip.py "pzqqt-ak3/${zip_name}" --kind pzqqt-7z
  elif [[ "${MELT_AK3_MODE:-osm0sis-menu}" == "marble-melt" ]]; then
    zip_name="Glow-Kernel-${build_ver}.zip"
    local release_seed="${RUNNER_TEMP:-/tmp}/melt-release-seed.zip"
    rm -f "${release_seed}"
    curl -fL --proto '=https' --tlsv1.2 --retry 3 --retry-all-errors \
      -o "${release_seed}" "${MELT_RELEASE_ZIP_URL}"
    python3 scripts/prepare_marble_melt.py \
      --release-zip "${release_seed}" \
      --ak3-dir pzqqt-ak3 \
      --dist-dir "${DIST_DIR}" \
      --symvers "${DIST_DIR}/Image_vmlinux.symvers"
    rm -f "${release_seed}"
    (
      cd pzqqt-ak3
      python3 ./make_package.py "${build_ver}"
    )
    if [[ ! -s "pzqqt-ak3/${zip_name}" ]]; then
      local candidate_zip
      for candidate_zip in \
        "pzqqt-ak3/Glow-Kernel-${build_ver}-multi.zip" \
        "pzqqt-ak3/Glow-marble-${build_ver}.zip" \
        "pzqqt-ak3/Glow-marble-${build_ver}-multi.zip" \
        "pzqqt-ak3/Melt-marble-${build_ver}.zip" \
        "pzqqt-ak3/Melt-marble-${build_ver}-multi.zip"; do
        if [[ -s "${candidate_zip}" ]]; then
          mv -f "${candidate_zip}" "pzqqt-ak3/${zip_name}"
          break
        fi
      done
    fi
    unzip -tq "pzqqt-ak3/${zip_name}" >/dev/null
    listing="$(unzip -Z1 "pzqqt-ak3/${zip_name}")"
    for required in anykernel.sh Image.7z _modules_hyperos.7z _dtb.7z bs_patches/ksu.p; do
      grep -Fxq "${required}" <<< "${listing}" || { echo "::error::ZIP missing ${required}" >&2; exit 1; }
    done
    local -a melt_verify=(
      "pzqqt-ak3/${zip_name}"
      --kind pzqqt-7z
      --require-entry Image.7z
      --require-entry _modules_hyperos.7z
      --require-entry _dtb.7z
      --require-entry bs_patches/ksu.p
    )
    if [[ -s "${DIST_DIR}/Image_susfs" ]]; then
      melt_verify+=(--require-entry bs_patches/susfs.p)
    fi
    python3 scripts/verify_ak3_zip.py "${melt_verify[@]}"
  else
    zip_name="Glow-Kernel-${build_ver}.zip"
    local susfs_ver ak_string sha_stock sha_ksu sha_susfs="-"
    susfs_ver="$(tr -d '\n' < release/susfs-version.txt 2>/dev/null || true)"
    susfs_ver="$(printf '%s' "${susfs_ver}" | sed -E 's/^#define[[:space:]]+SUSFS_VERSION[[:space:]]+"?([^"]+)"?$/\1/')"
    ak_string="marble Melt"
    [[ -n "${CUSTOM_LOCALVERSION:-}" ]] && ak_string="${ak_string} (${CUSTOM_LOCALVERSION#-})"
    ak_string="${ak_string} menu: KernelSU"
    if [[ -s "${DIST_DIR}/Image_susfs" ]]; then
      ak_string="${ak_string} + susfs"
      [[ -n "${susfs_ver}" ]] && ak_string="${ak_string} ${susfs_ver}"
    fi

    AK_KERNEL_STRING="${ak_string}" \
    AK_DEVICE_NAME_1="marble" \
    AK_DEVICE_NAME_2="marblein" \
      python3 scripts/render_ak3.py ak3/anykernel-patch.sh pzqqt-ak3/anykernel.sh

    cp -f "${DIST_DIR}/Image" pzqqt-ak3/Image
    mkdir -p pzqqt-ak3/bs_patches
    sha_stock="$(sha1sum "${DIST_DIR}/Image" | awk '{print $1}')"
    sha_ksu="$(sha1sum "${DIST_DIR}/Image_ksu" | awk '{print $1}')"
    [[ "${sha_ksu}" != "${sha_stock}" ]] || { echo "::error::KernelSU image is identical to Stock image" >&2; exit 1; }
    printf 'SHA1_STOCK="%s"\n' "${sha_stock}" > pzqqt-ak3/bs_patches/sha1.env

    make_melt_diff "ksu" "${DIST_DIR}/Image_ksu" "${sha_ksu}"
    if [[ -s "${DIST_DIR}/Image_susfs" ]]; then
      sha_susfs="$(sha1sum "${DIST_DIR}/Image_susfs" | awk '{print $1}')"
      [[ "${sha_susfs}" != "${sha_stock}" ]] || { echo "::error::SUSFS image is identical to Stock image" >&2; exit 1; }
      make_melt_diff "ksu-susfs" "${DIST_DIR}/Image_susfs" "${sha_susfs}"
    fi
    printf 'ksu;KernelSU;%s;%s\n' "${sha_ksu}" "${sha_susfs}" > pzqqt-ak3/bs_patches/managers.txt

    cp -f ak3/tools-extra/hpatchz ak3/tools-extra/keycheck pzqqt-ak3/tools/
    chmod 755 pzqqt-ak3/tools/hpatchz pzqqt-ak3/tools/keycheck
    if [[ -f pzqqt-kernel/out/.config && -f ak3/extras/ntsync.sh ]] && grep -Eq '^CONFIG_NTSYNC=y$' pzqqt-kernel/out/.config; then
      mkdir -p pzqqt-ak3/extras
      cp -f ak3/extras/ntsync.sh pzqqt-ak3/extras/ntsync.sh
      chmod 755 pzqqt-ak3/extras/ntsync.sh
    fi
    if [[ "${ENABLE_POST_BOOT_TWEAKS:-false}" == "true" && -f pzqqt-kernel/out/.config ]]; then
      local has_mglru=0 has_bbr=0 has_zstd=0 has_lz4=0
      grep -Eq '^CONFIG_LRU_GEN=y$' pzqqt-kernel/out/.config && has_mglru=1
      grep -Eq '^CONFIG_TCP_CONG_BBR=y$' pzqqt-kernel/out/.config && has_bbr=1
      if grep -Eq '^CONFIG_ZRAM=(y|m)$' pzqqt-kernel/out/.config; then
        grep -Eq '^CONFIG_(CRYPTO_ZSTD|ZRAM_DEF_COMP_ZSTD)=(y|m)$' pzqqt-kernel/out/.config && has_zstd=1
        grep -Eq '^CONFIG_(CRYPTO_LZ4|ZRAM_DEF_COMP_LZ4)=(y|m)$' pzqqt-kernel/out/.config && has_lz4=1
      fi
      if (( has_mglru + has_bbr + has_zstd + has_lz4 > 0 )); then
        mkdir -p pzqqt-ak3/extras
        printf 'HAS_MGLRU=%s\nHAS_BBR=%s\nHAS_ZSTD=%s\nHAS_LZ4=%s\n' \
          "${has_mglru}" "${has_bbr}" "${has_zstd}" "${has_lz4}" > pzqqt-ak3/extras/tweaks.env
      fi
    fi
    if [[ -f ak3/restore-boot.sh && -f pzqqt-ak3/META-INF/com/google/android/update-binary && -f pzqqt-ak3/META-INF/com/google/android/updater-script ]]; then
      mkdir -p pzqqt-ak3/extras/restore/META-INF/com/google/android
      cp -f pzqqt-ak3/META-INF/com/google/android/update-binary pzqqt-ak3/extras/restore/META-INF/com/google/android/update-binary
      cp -f pzqqt-ak3/META-INF/com/google/android/updater-script pzqqt-ak3/extras/restore/META-INF/com/google/android/updater-script
      chmod 755 pzqqt-ak3/extras/restore/META-INF/com/google/android/update-binary
      AK_KERNEL_STRING="Restore Original Kernel (marble)" \
      AK_DEVICE_NAME_1="marble" \
      AK_DEVICE_NAME_2="marblein" \
        python3 scripts/render_ak3.py ak3/restore-boot.sh pzqqt-ak3/extras/restore/anykernel.sh
      chmod 755 pzqqt-ak3/extras/restore/anykernel.sh
      local pzqqt_user_lc="${KBUILD_BUILD_USER:-}"
      pzqqt_user_lc="${pzqqt_user_lc,,}"
      if [[ -n "${KBUILD_BUILD_USER:-}" && -n "${KBUILD_BUILD_HOST:-}" && "${pzqqt_user_lc}" != "kleaf" && "${pzqqt_user_lc}" != "android-build" && "${pzqqt_user_lc}" != "build-user" && "${pzqqt_user_lc}" != "root" ]]; then
        printf '%s@%s\n' "${KBUILD_BUILD_USER}" "${KBUILD_BUILD_HOST}" > pzqqt-ak3/extras/restore/builder-identity.txt
      fi
    fi
    if [[ -f ak3/extras/kb-check.sh ]]; then
      mkdir -p pzqqt-ak3/extras
      cp -f ak3/extras/kb-check.sh pzqqt-ak3/extras/kb-check.sh
      chmod 755 pzqqt-ak3/extras/kb-check.sh
    fi
    rm -rf pzqqt-ak3/.git pzqqt-ak3/README.md "pzqqt-ak3/"*.placeholder
    (
      cd pzqqt-ak3
      zip -r9 "${zip_name}" . -x '.git/*'
    )
    unzip -tq "pzqqt-ak3/${zip_name}" >/dev/null
    listing="$(unzip -Z1 "pzqqt-ak3/${zip_name}")"
    for required in anykernel.sh META-INF/com/google/android/update-binary \
      META-INF/com/google/android/updater-script tools/ak3-core.sh tools/busybox \
      tools/magiskboot tools/hpatchz tools/keycheck Image \
      bs_patches/sha1.env bs_patches/managers.txt bs_patches/ksu.p; do
      grep -Fxq "${required}" <<< "${listing}" || { echo "::error::ZIP missing ${required}" >&2; exit 1; }
    done
    if [[ "${sha_susfs}" != "-" ]]; then
      grep -Fxq "bs_patches/ksu-susfs.p" <<< "${listing}" || { echo "::error::ZIP missing bs_patches/ksu-susfs.p" >&2; exit 1; }
    fi
    local -a osm_verify=(
      "pzqqt-ak3/${zip_name}"
      --kind menu
      --post-boot-tweaks "${ENABLE_POST_BOOT_TWEAKS:-false}"
    )
    [[ -f ak3/restore-boot.sh ]] && osm_verify+=(--expect-restore)
    [[ -f pzqqt-kernel/out/.config ]] && osm_verify+=(--config-file pzqqt-kernel/out/.config)
    python3 scripts/verify_ak3_zip.py "${osm_verify[@]}"
  fi

  [[ -s "pzqqt-ak3/${zip_name}" ]] || { echo "::error::Missing ${zip_name}" >&2; exit 1; }
  if [[ -d pzqqt-ak3/bs_patches ]]; then
    local -a audit_refresh=(--output release/kernel-audit.json --patch-dir pzqqt-ak3/bs_patches)
    [[ -f pzqqt-kernel/out/.config ]] && audit_refresh+=(--config-file pzqqt-kernel/out/.config)
    [[ -f "${DIST_DIR}/Image" ]] && audit_refresh+=(--image "${DIST_DIR}/Image")
    if [[ "${VARIANT}" == "bouquet" ]]; then
      local mdir
      for mdir in "${DIST_DIR}/vendor_boot_modules" "${DIST_DIR}/vendor_dlkm_modules" "${DIST_DIR}/alt_kernel_modules"; do
        [[ -d "${mdir}" ]] && audit_refresh+=(--modules-dir "${mdir}")
      done
      [[ -d "${DIST_DIR}/devicetree" ]] && audit_refresh+=(--dtbs-dir "${DIST_DIR}/devicetree")
    elif [[ "${MELT_AK3_MODE:-}" == "marble-melt" ]]; then
      [[ -d pzqqt-ak3/_modules_hyperos ]] && audit_refresh+=(--modules-dir pzqqt-ak3/_modules_hyperos)
      [[ -d pzqqt-ak3/_dtb ]] && audit_refresh+=(--dtbs-dir pzqqt-ak3/_dtb)
    fi
    python3 scripts/audit_kernel.py "${audit_refresh[@]}" || true
  fi
  cp -f "pzqqt-ak3/${zip_name}" "release/${zip_name}"
  ( cd release && sha256sum "${zip_name}" > "${zip_name}.sha256" )

  if [[ "${BUILD_BOOT_IMG:-false}" == "true" ]]; then
    local boot_src="${DIST_DIR}/Image" boot_suffix="stock"
    if [[ -s "${DIST_DIR}/Image_susfs" ]]; then
      boot_src="${DIST_DIR}/Image_susfs"
      boot_suffix="ksu-susfs"
    elif [[ -s "${DIST_DIR}/Image_ksu" ]]; then
      boot_src="${DIST_DIR}/Image_ksu"
      boot_suffix="ksu"
    fi
    python3 scripts/make_boot_img.py \
      --kernel "${boot_src}" \
      --output "release/boot-${zip_name%.zip}-${boot_suffix}.img" \
      --write-sha256
  fi

  SUSFS_INCLUDED="$([[ -s "${DIST_DIR}/Image_susfs" ]] && echo true || echo false)" \
  KSU_REF="${INPUT_KSU_REF}" \
    python3 scripts/write_metadata.py \
      --release-dir release \
      --zip-name "${zip_name}" \
      --pzqqt-summary \
      --step-summary "${GITHUB_STEP_SUMMARY}"
}

case "${stage}" in
  resolve)        stage_resolve ;;
  prepare-tools)  stage_prepare_tools ;;
  prepare-kernel) stage_prepare_kernel ;;
  build-stock)    stage_build_stock ;;
  build-ksu)      stage_build_ksu ;;
  build-susfs)    stage_build_susfs ;;
  record-stats)   stage_record_stats ;;
  package)        stage_package ;;
  *)
    echo "::error::Unknown pzqqt_ci.sh stage '${stage}'" >&2
    exit 1
    ;;
esac
