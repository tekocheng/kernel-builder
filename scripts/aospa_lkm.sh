#!/usr/bin/env bash
# Stage runner for standalone AOSPA Marble LKM builds (kernelsu.ko + nomount.ko).
set -euo pipefail

ROOT="${ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
CONFIG_FILE="${CONFIG_FILE:-${ROOT}/config/aospa-lkm.json}"
KERNEL_TREE="${KERNEL_TREE:-${ROOT}/kernel_platform/xiaomi/sm8450}"
MODULES_TREE="${MODULES_TREE:-${ROOT}/kernel_platform/xiaomi/sm8450-modules}"
DT_TREE="${DT_TREE:-${ROOT}/kernel_platform/xiaomi/sm8450-devicetrees}"

trim() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "$s"
}

append_github_env() {
  local key="$1" value="$2"
  if [[ -n "${GITHUB_ENV:-}" ]]; then
    printf '%s=%s\n' "$key" "$value" >> "$GITHUB_ENV"
  fi
}

append_github_output() {
  local key="$1" value="$2"
  if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    printf '%s=%s\n' "$key" "$value" >> "$GITHUB_OUTPUT"
  fi
}

revision_of() {
  local path="$1"
  if git -C "$path" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git -C "$path" rev-parse HEAD
  else
    printf '%s' "unavailable"
  fi
}

vermagic_of() {
  local ko="$1" val="" modinfo_bin=""
  if command -v modinfo >/dev/null 2>&1; then
    modinfo_bin="$(command -v modinfo)"
  elif [[ -x /sbin/modinfo ]]; then
    modinfo_bin="/sbin/modinfo"
  fi
  if [[ -n "$modinfo_bin" ]]; then
    val="$("$modinfo_bin" -F vermagic "$ko" 2>/dev/null | head -n1 || true)"
  fi
  if [[ -z "$val" ]] && command -v strings >/dev/null 2>&1; then
    val="$(strings "$ko" | grep -m1 '^vermagic=' | cut -d= -f2- || true)"
  fi
  printf '%s' "$val"
}

verify_elf_ko() {
  local ko="$1"
  [[ -s "$ko" ]] || { echo "::error::Missing or empty LKM file: ${ko}" >&2; exit 1; }
  python3 - "$ko" <<'PY'
import sys
with open(sys.argv[1], "rb") as f:
    magic = f.read(4)
if magic != b"\x7fELF":
    sys.exit(f"Invalid ELF header in {sys.argv[1]}: {magic!r}")
PY
}

verify_git_ref() {
  local dir="$1" ref="$2" label="${3:-ref}"
  local actual expected
  actual="$(git -C "$dir" rev-parse HEAD)"
  expected="$(git -C "$dir" rev-parse "${ref}^{commit}" 2>/dev/null || git -C "$dir" rev-parse "origin/${ref}^{commit}")"
  if [[ "$actual" != "$expected" ]]; then
    echo "Requested ${label} '${ref}' resolved to ${expected}, but checked out ${actual}" >&2
    exit 1
  fi
}

stage_prepare_matrix() {
  local chosen ksu_ref include_nomount variants_json
  chosen="$(trim "${KSU_VARIANT:-}")"
  ksu_ref="$(trim "${KSU_REF:-}")"
  include_nomount="$(trim "${INCLUDE_NOMOUNT:-true}")"
  variants_json="$(python3 - "$CONFIG_FILE" "$chosen" "$ksu_ref" "$include_nomount" <<'PY'
import json
import sys

cfg_path, chosen, ksu_ref, include_nomount = sys.argv[1:5]
with open(cfg_path, encoding="utf-8") as fh:
    cfg = json.load(fh)
known = list(cfg["variants"].keys())

if chosen == "All":
    if ksu_ref:
        sys.exit("Error: ksu_ref cannot be used when ksu_variant is All.")
    result = known
elif chosen == "NoMount-only":
    if include_nomount.lower() != "true":
        sys.exit("Error: include_nomount must be true when ksu_variant is NoMount-only.")
    if ksu_ref:
        sys.exit("Error: ksu_ref cannot be used when ksu_variant is NoMount-only.")
    result = ["NoMount-only"]
elif chosen in known:
    result = [chosen]
else:
    sys.exit(f"Error: unsupported ksu_variant '{chosen}' (allowed: {', '.join(known)}, NoMount-only, All)")

print(json.dumps(result, separators=(",", ":")))
PY
)"
  append_github_output "variants" "$variants_json"
  echo "Resolved AOSPA LKM matrix: ${variants_json}"
}

stage_resolve_variant() {
  local variant output_lines k v
  variant="$(trim "${KSU_VARIANT:-}")"
  [[ -n "$variant" ]] || { echo "Error: KSU_VARIANT must be set" >&2; exit 1; }
  output_lines="$(python3 - "$CONFIG_FILE" "$variant" <<'PY'
import json
import sys

cfg_path, variant = sys.argv[1:3]
with open(cfg_path, encoding="utf-8") as fh:
    cfg = json.load(fh)
variants = cfg["variants"]
if variant == "NoMount-only":
    print("include_ksu=false")
    print("artifact_name=lkm-nomount-only")
    print("repo=")
    print("branch=")
elif variant in variants:
    entry = variants[variant]
    print("include_ksu=true")
    print(f"artifact_name=lkm-{variant}")
    print(f"repo={entry['repo']}")
    print(f"branch={entry['branch']}")
else:
    sys.exit(f"Unsupported KernelSU LKM variant: {variant}")
PY
)"
  while IFS='=' read -r k v; do
    [[ -n "$k" ]] || continue
    append_github_output "$k" "$v"
    echo "${k}=${v}"
  done <<< "$output_lines"
}

stage_prepare_manifest() {
  local branch in_manifest out_manifest
  branch="$(trim "${SOURCE_BRANCH:-}")"
  in_manifest="${IN_MANIFEST:-${ROOT}/lkm/manifest.xml}"
  out_manifest="${OUT_MANIFEST:-}"
  [[ -n "$branch" ]] || { echo "Error: SOURCE_BRANCH must be set" >&2; exit 1; }
  [[ -n "$out_manifest" ]] || { echo "Error: OUT_MANIFEST must be set" >&2; exit 1; }
  mkdir -p "$(dirname "$out_manifest")"
  python3 - "$CONFIG_FILE" "$in_manifest" "$out_manifest" "$branch" <<'PY'
import json
import sys
import xml.etree.ElementTree as ET

cfg_path, in_path, out_path, target_branch = sys.argv[1:5]
with open(cfg_path, encoding="utf-8") as fh:
    cfg = json.load(fh)
branches = set(cfg["branches"])
if target_branch not in branches:
    sys.exit(f"Unsupported source branch: {target_branch} (allowed: {', '.join(cfg['branches'])})")

tree = ET.parse(in_path)
root = tree.getroot()
updated = 0
for project in root.findall("project"):
    if project.attrib.get("revision") in branches:
        project.attrib["revision"] = target_branch
        updated += 1
if updated == 0:
    sys.exit(f"No projects in {in_path} matched known branches {sorted(branches)}")

tree.write(out_path, encoding="utf-8", xml_declaration=True)
print(f"Prepared AOSPA LKM manifest for branch '{target_branch}' ({updated} projects) -> {out_path}")
PY
}

resolve_github_sha() {
  local gh_repo="$1" ref="$2"
  local -a auth_args=()
  local token="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
  if [[ -n "$token" ]]; then
    auth_args=(-H "Authorization: Bearer ${token}")
  fi
  curl -fsSL --retry 3 --retry-all-errors \
    -H "Accept: application/vnd.github+json" \
    "${auth_args[@]}" \
    "https://api.github.com/repos/${gh_repo}/commits/${ref}" \
    | python3 -c 'import json, sys; print(json.load(sys.stdin)["sha"])'
}

checkout_repo_ref() {
  local dir="$1" gh_repo="$2" ref="$3" label="$4" target_sha=""
  if [[ ! -d "$dir" ]]; then
    echo "Error: ${label} directory not found: ${dir}" >&2
    exit 1
  fi
  if target_sha="$(git -C "$dir" rev-parse --verify "${ref}^{commit}" 2>/dev/null)"; then
    git -C "$dir" checkout --detach --quiet "$target_sha"
    echo "Checked out ${label} @ ${target_sha} (local)"
    return 0
  fi
  if [[ "${GH_API_RESOLVE:-true}" == "true" ]]; then
    target_sha="$(resolve_github_sha "$gh_repo" "$ref" 2>/dev/null || true)"
  fi
  if [[ -n "$target_sha" ]]; then
    if ! git -C "$dir" fetch --depth=1 origin "$target_sha" 2>/dev/null; then
      git -C "$dir" fetch origin "$target_sha"
    fi
    git -C "$dir" checkout --detach --quiet "$target_sha"
  else
    if git -C "$dir" fetch --depth=1 origin "$ref" 2>/dev/null; then
      target_sha="$(git -C "$dir" rev-parse FETCH_HEAD)"
      git -C "$dir" checkout --detach --quiet "$target_sha"
    else
      if [[ -f "$(git -C "$dir" rev-parse --git-dir)/shallow" ]]; then
        git -C "$dir" fetch --unshallow origin
      else
        git -C "$dir" fetch origin
      fi
      target_sha="$(git -C "$dir" rev-parse --verify "${ref}^{commit}")"
      git -C "$dir" checkout --detach --quiet "$target_sha"
    fi
  fi
  echo "Checked out ${label} @ ${target_sha} (requested: ${ref})"
}

stage_checkout_kernel_ref() {
  local ref_input triple_re k_ref m_ref d_ref
  ref_input="$(trim "${KERNEL_REF:-}")"
  [[ -n "$ref_input" ]] || return 0

  triple_re='([0-9a-fA-F]{7,40})-m([0-9a-fA-F]{7,40})-d([0-9a-fA-F]{7,40})'
  if [[ "$ref_input" =~ $triple_re ]]; then
    k_ref="${BASH_REMATCH[1]}"
    m_ref="${BASH_REMATCH[2]}"
    d_ref="${BASH_REMATCH[3]}"
    echo "Detected AOSPA revision triple: kernel=${k_ref}, modules=${m_ref}, dt=${d_ref}"
    checkout_repo_ref "$KERNEL_TREE" "aospa-shadedark/android_kernel_xiaomi_sm8450" "$k_ref" "kernel"
    checkout_repo_ref "$MODULES_TREE" "aospa-shadedark/android_kernel_xiaomi_sm8450-modules" "$m_ref" "modules"
    checkout_repo_ref "$DT_TREE" "aospa-shadedark/android_kernel_xiaomi_sm8450-devicetrees" "$d_ref" "devicetrees"
  else
    checkout_repo_ref "$KERNEL_TREE" "aospa-shadedark/android_kernel_xiaomi_sm8450" "$ref_input" "kernel"
  fi
}

stage_setup_ksu() {
  local ksu_repo ksu_branch ksu_override target_ref setup_script=""
  local ksu_dir="" link target candidate d ksu_ref
  ksu_repo="$(trim "${KSU_REPO:-}")"
  ksu_branch="$(trim "${KSU_BRANCH:-}")"
  ksu_override="$(trim "${KSU_REF_OVERRIDE:-}")"
  [[ -n "$ksu_repo" && -n "$ksu_branch" ]] || { echo "Error: KSU_REPO and KSU_BRANCH must be set" >&2; exit 1; }
  target_ref="${ksu_override:-$ksu_branch}"

  cd "$KERNEL_TREE"
  rm -rf KernelSU KernelSU-Next

  if [[ -n "${SETUP_SCRIPT_PATH:-}" ]]; then
    setup_script="$SETUP_SCRIPT_PATH"
  else
    setup_script="$(mktemp "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/ksu-setup.XXXXXX")"
    trap 'rm -f "$setup_script"' RETURN
    curl --fail --location --retry 5 --retry-all-errors \
      "https://raw.githubusercontent.com/${ksu_repo}/${target_ref}/kernel/setup.sh" \
      -o "$setup_script"
  fi
  bash "$setup_script" "$target_ref"

  for link in drivers/kernelsu common/drivers/kernelsu; do
    if [[ -L "$link" ]]; then
      target="$(realpath "$link" 2>/dev/null || true)"
      if [[ -n "$target" && -d "$target" ]]; then
        candidate="$(dirname "$target")"
        if git -C "$candidate" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
          ksu_dir="$candidate"
          break
        fi
      fi
    fi
  done
  if [[ -z "$ksu_dir" ]]; then
    for d in KernelSU KernelSU-Next; do
      if [[ -d "$d/kernel" ]]; then
        ksu_dir="$d"
        break
      fi
    done
  fi
  [[ -n "$ksu_dir" ]] || { echo "Error: KernelSU directory not found after setup.sh" >&2; exit 1; }

  ksu_ref="$(git -C "$ksu_dir" rev-parse HEAD)"
  if [[ -n "$ksu_override" ]]; then
    verify_git_ref "$ksu_dir" "$ksu_override" "ksu_ref"
  fi
  append_github_env "KSU_REF" "$ksu_ref"
  echo "Selected ${ksu_repo} @ ${target_ref} (${ksu_ref}) in ${ksu_dir}"
}

stage_setup_nomount() {
  local nm_repo nm_override setup_script="" nm_ref nm_tag
  nm_repo="$(trim "${NOMOUNT_REPO:-maxsteeel/nomount}")"
  nm_override="$(trim "${NOMOUNT_REF_OVERRIDE:-}")"

  cd "$KERNEL_TREE"
  if [[ -n "${SETUP_SCRIPT_PATH:-}" ]]; then
    setup_script="$SETUP_SCRIPT_PATH"
  else
    setup_script="$(mktemp "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/nomount-setup.XXXXXX")"
    trap 'rm -f "$setup_script"' RETURN
    if [[ -n "$nm_override" ]]; then
      curl --fail --location --retry 5 --retry-all-errors \
        "https://raw.githubusercontent.com/${nm_repo}/${nm_override}/kernel/setup.sh" \
        -o "$setup_script"
    else
      curl --fail --location --retry 5 --retry-all-errors \
        "https://raw.githubusercontent.com/${nm_repo}/HEAD/kernel/setup.sh" \
        -o "$setup_script"
    fi
  fi

  if [[ -n "$nm_override" ]]; then
    bash "$setup_script" "$nm_override"
  else
    bash "$setup_script"
  fi

  nm_ref="$(git -C NoMount rev-parse HEAD)"
  nm_tag="$(git -C NoMount describe --tags --exact-match 2>/dev/null || true)"
  if [[ -n "$nm_override" ]]; then
    verify_git_ref NoMount "$nm_override" "nomount_ref"
  fi
  append_github_env "NOMOUNT_REF" "$nm_ref"
  append_github_env "NOMOUNT_TAG" "$nm_tag"
  echo "Selected ${nm_repo} @ ${nm_tag:-HEAD} (${nm_ref})"
}

stage_build() {
  local clang_dir include_ksu include_nomount use_ccache debug_mode log_file clang_bin
  local lkm_vermagic="" nomount_vermagic="" ksu_version="" ksu_mgr_pkg="" ksu_mgr_hash=""
  clang_dir="${CLANG_DIR:-clang-r596125}"
  include_ksu="${INCLUDE_KSU:-true}"
  include_nomount="${INCLUDE_NOMOUNT:-true}"
  use_ccache="${USE_CCACHE:-false}"
  debug_mode="${DEBUG_MODE:-false}"
  log_file="${LOG_FILE:-${ROOT}/build-output.log}"

  cd "$KERNEL_TREE"
  clang_bin="$(realpath "../../clang/${clang_dir}/bin")"
  export PATH="${clang_bin}:${PATH}"
  export INCLUDE_KSU="$include_ksu" INCLUDE_NOMOUNT="$include_nomount" USE_CCACHE="$use_ccache" CLANG_DIR="$clang_dir"

  ./build.sh marble --only-lkm 2>&1 | tee "$log_file"

  if [[ "$include_ksu" == "true" ]]; then
    ksu_version="$(grep -m1 -E '^-- .*SU[^:]* version( code)?: [0-9]+' "$log_file" | sed -E 's/.* version( code)?: ([0-9]+).*/\2/' || true)"
    ksu_mgr_pkg="$(grep -m1 -E '^-- .*Manager package name: .+' "$log_file" | sed -E 's/.*Manager package name: *([^ ]+) *$/\1/' || true)"
    ksu_mgr_hash="$(grep -m1 -E '^-- .*Manager signature hash: [0-9a-fA-F]+' "$log_file" | sed -E 's/.*Manager signature hash: *([0-9a-fA-F]+) *$/\1/' || true)"
    append_github_env "KSU_VERSION" "$ksu_version"
    append_github_env "KSU_MANAGER_PKG" "$ksu_mgr_pkg"
    append_github_env "KSU_MANAGER_HASH" "$ksu_mgr_hash"

    grep -q '^CONFIG_KSU=m$' out/.config || { echo "::error::CONFIG_KSU=m missing in out/.config" >&2; exit 1; }
    verify_elf_ko out/kernelsu.ko
    lkm_vermagic="$(vermagic_of out/kernelsu.ko)"
    echo "kernelsu.ko vermagic: ${lkm_vermagic:-unavailable}"
  fi

  if [[ "$include_nomount" == "true" ]]; then
    grep -q '^CONFIG_NOMOUNT=m$' out/.config || { echo "::error::CONFIG_NOMOUNT=m missing in out/.config" >&2; exit 1; }
    verify_elf_ko out/nomount.ko
    nomount_vermagic="$(vermagic_of out/nomount.ko)"
    echo "nomount.ko vermagic: ${nomount_vermagic:-unavailable}"
    if [[ -n "$lkm_vermagic" && -n "$nomount_vermagic" && "$lkm_vermagic" != "$nomount_vermagic" ]]; then
      echo "::error::Vermagic mismatch between kernelsu.ko and nomount.ko!" >&2
      exit 1
    fi
    lkm_vermagic="${lkm_vermagic:-$nomount_vermagic}"
  fi

  if [[ "$debug_mode" == "true" ]]; then
    ls -lh out/*.ko || true
  fi
  if [[ "$use_ccache" == "true" ]] && command -v ccache >/dev/null 2>&1; then
    ccache --show-stats || true
  fi
  append_github_env "LKM_VERMAGIC" "$lkm_vermagic"
}

stage_stage() {
  local dist_dir info_file include_ksu include_nomount nm_zip manifest_rev
  local mod ko_path vermagic_val sha_val bundle_zip
  dist_dir="${DIST_DIR:-${ROOT}/lkm-dist}"
  info_file="${INFO_FILE:-${ROOT}/build-info.txt}"
  include_ksu="${INCLUDE_KSU:-true}"
  include_nomount="${INCLUDE_NOMOUNT:-true}"
  nm_zip="${NOMOUNT_MODULE_ZIP:-}"

  manifest_rev="$(revision_of "${ROOT}/.repo/manifests")"
  if [[ "$manifest_rev" == "unavailable" ]]; then
    manifest_rev="$(revision_of "$ROOT")"
  fi

  {
    echo "Build metadata"
    echo "=============="
    echo "Target: marble"
    echo "AOSPA source branch: ${SOURCE_BRANCH:-unknown}"
    echo "Kernel source repository: aospa-shadedark/android_kernel_xiaomi_sm8450"
    echo "Device kernel repository: aospa-shadedark/android_device_xiaomi_marble-kernel"
    echo "Build type: aospa-lkm"
    echo "Workflow: ${GITHUB_WORKFLOW:-local}"
    echo "Run ID: ${GITHUB_RUN_ID:-local}"
    echo "Build UTC: $(date -u +'%Y-%m-%dT%H:%M:%SZ')"
    echo "Clang: ${CLANG_DIR:-clang-r596125}"
    echo "ccache enabled: ${USE_CCACHE:-false}"
    echo "KernelSU enabled: ${include_ksu}"
    if [[ "$include_ksu" != "false" ]]; then
      echo "KernelSU variant: ${KSU_VARIANT:-unknown}"
      echo "KernelSU repository: ${KSU_REPO:-unknown}"
      echo "KernelSU ref: ${KSU_REF:-unknown}"
      echo "KernelSU version: ${KSU_VERSION:-unknown}"
      [[ -n "${KSU_MANAGER_PKG:-}" ]] && echo "KernelSU manager package: ${KSU_MANAGER_PKG}"
      [[ -n "${KSU_MANAGER_HASH:-}" ]] && echo "KernelSU manager signature hash: ${KSU_MANAGER_HASH}"
    fi
    echo "NoMount enabled: ${include_nomount}"
    if [[ "$include_nomount" != "false" ]]; then
      echo "NoMount repository: ${NOMOUNT_REPO:-maxsteeel/nomount}"
      [[ -n "${NOMOUNT_TAG:-}" ]] && echo "NoMount tag: ${NOMOUNT_TAG}"
      [[ -n "${NOMOUNT_ABI_VERSION:-}" ]] && echo "NoMount driver ABI: v${NOMOUNT_ABI_VERSION}"
      echo "NoMount ref: ${NOMOUNT_REF:-unknown}"
    fi
    echo
    echo "Synced source revisions"
    echo "-----------------------"
    echo "Manifest repository: ${manifest_rev}"
    echo "Kernel: $(revision_of "$KERNEL_TREE")"
    echo "Device kernel: $(revision_of "${ROOT}/device/xiaomi/marble-kernel")"
    echo "Build tools: $(revision_of "${ROOT}/kernel_platform/build")"
    echo "Device trees: $(revision_of "$DT_TREE")"
    echo "Vendor modules: $(revision_of "$MODULES_TREE")"
    echo
    echo "Built LKM outputs"
    echo "-----------------"
    local -a modules=()
    [[ "$include_ksu" != "false" ]] && modules+=(kernelsu.ko)
    [[ "$include_nomount" != "false" ]] && modules+=(nomount.ko)
    for mod in "${modules[@]}"; do
      ko_path="${KERNEL_TREE}/out/${mod}"
      if [[ -s "$ko_path" ]]; then
        vermagic_val="$(vermagic_of "$ko_path")"
        sha_val="$(sha256sum "$ko_path" | awk '{print $1}')"
        echo "${mod}:"
        echo "  Size: $(stat -c%s "$ko_path") bytes"
        echo "  Vermagic: ${vermagic_val:-unavailable}"
        echo "  SHA256: ${sha_val}"
      else
        echo "${mod}: missing"
      fi
    done
    if [[ "$include_nomount" != "false" && -n "$nm_zip" && -s "$nm_zip" ]]; then
      sha_val="$(sha256sum "$nm_zip" | awk '{print $1}')"
      echo "$(basename "$nm_zip") (flashable NoMount metamodule):"
      echo "  Size: $(stat -c%s "$nm_zip") bytes"
      [[ -n "${NOMOUNT_KO_PATH:-}" ]] && echo "  Module LKM: ${NOMOUNT_KO_PATH}"
      echo "  SHA256: ${sha_val}"
    fi
    echo
    echo "Kernel configuration"
    echo "--------------------"
    if [[ -f "${KERNEL_TREE}/out/.config" ]]; then
      grep -E '^(CONFIG_KSU|CONFIG_NOMOUNT|CONFIG_LTO_CLANG_FULL|CONFIG_LTO_NONE)=' "${KERNEL_TREE}/out/.config" || true
    fi
  } > "$info_file"

  if command -v repo >/dev/null 2>&1 && [[ -d "${ROOT}/.repo" ]]; then
    (cd "$ROOT" && repo manifest -r -o "${ROOT}/resolved-manifest.xml") || true
  fi

  rm -rf "$dist_dir"
  mkdir -p "$dist_dir"
  cp -f "$info_file" "${dist_dir}/build-info.txt"
  [[ -s "${ROOT}/resolved-manifest.xml" ]] && cp -f "${ROOT}/resolved-manifest.xml" "${dist_dir}/"
  if [[ "$include_ksu" != "false" ]]; then
    cp -f "${KERNEL_TREE}/out/kernelsu.ko" "${dist_dir}/"
  fi
  if [[ "$include_nomount" != "false" ]]; then
    cp -f "${KERNEL_TREE}/out/nomount.ko" "${dist_dir}/"
    [[ -n "$nm_zip" && -s "$nm_zip" ]] && cp -f "$nm_zip" "${dist_dir}/"
  fi

  if [[ "$include_ksu" != "false" && -s "${dist_dir}/kernelsu.ko" ]]; then
    bundle_zip="${ROOT}/kernelsu-lkm-${KSU_VARIANT:-KernelSU}-${SOURCE_BRANCH:-calcite}-r${RUN_NUMBER:-0}.zip"
    rm -f "$bundle_zip"
    python3 - "$dist_dir" "$bundle_zip" <<'PY'
import os, sys, zipfile
dist_dir, out_zip = sys.argv[1:3]
with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
    for fname in sorted(os.listdir(dist_dir)):
        if fname.startswith("NoMount-marble-") and fname.endswith(".zip"):
            continue
        full = os.path.join(dist_dir, fname)
        if os.path.isfile(full):
            zf.write(full, arcname=fname)
PY
    append_github_env "KSU_BUNDLE_ZIP" "$bundle_zip"
  fi
  ls -lh "$dist_dir/"
}

cmd="${1:-}"
case "$cmd" in
  prepare-matrix) stage_prepare_matrix ;;
  resolve-variant) stage_resolve_variant ;;
  prepare-manifest) stage_prepare_manifest ;;
  checkout-kernel-ref) stage_checkout_kernel_ref ;;
  setup-ksu) stage_setup_ksu ;;
  setup-nomount) stage_setup_nomount ;;
  build) stage_build ;;
  stage) stage_stage ;;
  *)
    echo "Usage: $0 <prepare-matrix|resolve-variant|prepare-manifest|checkout-kernel-ref|setup-ksu|setup-nomount|build|stage>" >&2
    exit 2
    ;;
esac
