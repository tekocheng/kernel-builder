#!/usr/bin/env bash
# Send a Telegram message about a started or finished build job. A successful build also sends its zip.
# Does nothing when the bot secrets are not set, and never fails the job.
set -uo pipefail

trim_ws() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "${s}"
}

is_false_flag() {
  local v
  v="$(trim_ws "${1:-}")"
  v="${v,,}"
  [[ "${v}" == "false" || "${v}" == "0" || "${v}" == "no" ]]
}

is_true_flag() {
  local v
  v="$(trim_ws "${1:-}")"
  v="${v,,}"
  [[ "${v}" == "true" || "${v}" == "1" || "${v}" == "yes" ]]
}

TELEGRAM_BOT_TOKEN="$(trim_ws "${TELEGRAM_BOT_TOKEN:-}")"
TELEGRAM_CHAT_ID="$(trim_ws "${TELEGRAM_CHAT_ID:-}")"
TELEGRAM_ADMIN_CHAT_ID="$(trim_ws "${TELEGRAM_ADMIN_CHAT_ID:-}")"
TELEGRAM_TOPIC_ID="$(trim_ws "${TELEGRAM_TOPIC_ID:-}")"
TELEGRAM_THREAD_ID="$(trim_ws "${TELEGRAM_THREAD_ID:-}")"
RELEASE_TAG="$(trim_ws "${RELEASE_TAG:-}")"
ORIGINAL_CHAT_ID="${TELEGRAM_CHAT_ID}"
ROUTED_TO_ADMIN="${ROUTED_TO_ADMIN:-0}"
PROMOTE_ONLY_ENABLED="${PROMOTE_ONLY_ENABLED:-false}"
if is_true_flag "${TELEGRAM_PROMOTE_ONLY:-false}" || is_true_flag "${DRAFT_RELEASE:-false}"; then
  PROMOTE_ONLY_ENABLED="true"
fi
DEFER_PROMOTE_BUTTON_ENABLED="false"
if is_true_flag "${DEFER_PROMOTE_BUTTON:-false}"; then
  DEFER_PROMOTE_BUTTON_ENABLED="true"
fi

# Hold public channel delivery when the pre-publish quality gate failed:
# route a concise admin-only DM alert instead (or skip cleanly if no admin chat ID is set).
if [[ -z "${NOTIFY_ONE_CHAT:-}" && "${JOB_STATUS:-unknown}" == "success" && "${QUALITY_GATE_PASSED:-true}" == "false" ]]; then
  if [[ -n "${TELEGRAM_ADMIN_CHAT_ID}" ]]; then
    echo "::warning::Pre-publish quality gate failed; holding public Telegram channel and alerting admin DM only."
    TELEGRAM_CHAT_ID=""
    TELEGRAM_ADMIN_NOTIFY_SUCCESS="true"
  else
    echo "::warning::Pre-publish quality gate failed; skipping public Telegram channel upload."
    exit 0
  fi
fi

# Beta channel routing: when RELEASE_CHANNEL=beta, deliver ONLY to TELEGRAM_BETA_CHAT_ID
# (if set) or TELEGRAM_ADMIN_CHAT_ID so experimental builds never touch the public channel.
RELEASE_CHANNEL_LC="$(trim_ws "${RELEASE_CHANNEL:-stable}")"
RELEASE_CHANNEL_LC="${RELEASE_CHANNEL_LC,,}"
TELEGRAM_BETA_CHAT_ID="$(trim_ws "${TELEGRAM_BETA_CHAT_ID:-}")"
if [[ -z "${NOTIFY_ONE_CHAT:-}" && "${JOB_STATUS:-unknown}" == "success" && "${QUALITY_GATE_PASSED:-true}" != "false" && "${RELEASE_CHANNEL_LC}" == "beta" ]]; then
  if [[ -n "${TELEGRAM_BETA_CHAT_ID}" ]]; then
    echo "Beta channel build: routing Telegram upload to TELEGRAM_BETA_CHAT_ID (public channel untouched)."
    TELEGRAM_CHAT_ID="${TELEGRAM_BETA_CHAT_ID}"
    TELEGRAM_TOPIC_ID=""
    TELEGRAM_THREAD_ID=""
    TELEGRAM_TOPIC_MAP=""
  elif [[ -n "${TELEGRAM_ADMIN_CHAT_ID}" ]]; then
    echo "Beta channel build: routing Telegram upload to TELEGRAM_ADMIN_CHAT_ID (public channel untouched)."
    TELEGRAM_CHAT_ID="${TELEGRAM_ADMIN_CHAT_ID}"
    TELEGRAM_TOPIC_ID=""
    TELEGRAM_THREAD_ID=""
    TELEGRAM_TOPIC_MAP=""
    ROUTED_TO_ADMIN=1
    NOTIFY_ADMIN_DM=1
    TELEGRAM_AUTO_PIN="false"
    TELEGRAM_ADMIN_NOTIFY_SUCCESS="false"
  else
    echo "::warning::Beta channel build skipped Telegram upload: neither TELEGRAM_BETA_CHAT_ID nor TELEGRAM_ADMIN_CHAT_ID is set."
    exit 0
  fi
# Promote-only / Draft routing: send the initial ZIP strictly to TELEGRAM_ADMIN_CHAT_ID
# with a 1-tap [Promote to Public] button; the public channel only receives the ZIP on /promote.
elif [[ -z "${NOTIFY_ONE_CHAT:-}" && "${JOB_STATUS:-unknown}" == "success" && "${QUALITY_GATE_PASSED:-true}" != "false" && "${PROMOTE_ONLY_ENABLED}" == "true" ]]; then
  if [[ -n "${TELEGRAM_ADMIN_CHAT_ID}" ]]; then
    echo "Promote-only/draft build: uploading initial ZIP to TELEGRAM_ADMIN_CHAT_ID only (public channel untouched until /promote)."
    TELEGRAM_CHAT_ID="${TELEGRAM_ADMIN_CHAT_ID}"
    TELEGRAM_TOPIC_ID=""
    TELEGRAM_THREAD_ID=""
    TELEGRAM_TOPIC_MAP=""
    ROUTED_TO_ADMIN=1
    NOTIFY_ADMIN_DM=1
    TELEGRAM_AUTO_PIN="false"
    TELEGRAM_ADMIN_NOTIFY_SUCCESS="false"
  else
    echo "::warning::Promote-only/draft build skipped Telegram upload: TELEGRAM_ADMIN_CHAT_ID is not set (public channel untouched)."
    exit 0
  fi
fi

# Route non-success alerts (started, failure, cancelled) to TELEGRAM_ADMIN_CHAT_ID when set,
# keeping the public channel (TELEGRAM_CHAT_ID) strictly for finished successful ZIP releases.
if [[ "${JOB_STATUS:-unknown}" != "success" && -n "${TELEGRAM_ADMIN_CHAT_ID}" ]]; then
  TELEGRAM_CHAT_ID="${TELEGRAM_ADMIN_CHAT_ID}"
  TELEGRAM_TOPIC_ID=""
  TELEGRAM_THREAD_ID=""
  TELEGRAM_TOPIC_MAP=""
  ROUTED_TO_ADMIN=1
fi

if [[ -z "${TELEGRAM_BOT_TOKEN}" ]]; then
  echo "Telegram notification skipped: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not set"
  exit 0
fi

# Admin-only setup (TELEGRAM_ADMIN_CHAT_ID set without public TELEGRAM_CHAT_ID):
# deliver a concise admin success DM instead of silently dropping success notifications.
if [[ -z "${TELEGRAM_CHAT_ID}" ]]; then
  if [[ -z "${NOTIFY_ONE_CHAT:-}" && "${JOB_STATUS:-unknown}" == "success" && -n "${TELEGRAM_ADMIN_CHAT_ID}" ]]; then
    if is_false_flag "${TELEGRAM_ADMIN_NOTIFY_SUCCESS:-true}"; then
      echo "Telegram notification skipped: TELEGRAM_CHAT_ID is not set and TELEGRAM_ADMIN_NOTIFY_SUCCESS=false"
      exit 0
    fi
    mapfile -t _adm_only_ids < <(printf '%s\n' "${TELEGRAM_ADMIN_CHAT_ID}" | tr ',\t\r ' '\n' | sed '/^$/d')
    for _raw_adm in "${_adm_only_ids[@]}"; do
      _adm_target="${_raw_adm}"
      _adm_topic=""
      if [[ "${_raw_adm}" =~ ^([^:]+):([0-9]+)$ ]]; then
        _adm_target="${BASH_REMATCH[1]}"
        _adm_topic="${BASH_REMATCH[2]}"
      fi
      echo "Telegram admin DM (success)"
      NOTIFY_ONE_CHAT=1 NOTIFY_ADMIN_DM=1 ROUTED_TO_ADMIN=1 TELEGRAM_ADMIN_CHAT_ID="" TELEGRAM_AUTO_PIN=false SEND_ZIP=false \
        TELEGRAM_CHAT_ID="${_adm_target}" TELEGRAM_TOPIC_ID="${_adm_topic}" TELEGRAM_THREAD_ID="" TELEGRAM_TOPIC_MAP="" \
        bash "${BASH_SOURCE[0]}" || true
    done
    exit 0
  fi
  echo "Telegram notification skipped: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not set"
  exit 0
fi

if [[ "${JOB_STATUS:-unknown}" == "started" ]]; then
  if is_false_flag "${TELEGRAM_NOTIFY_START:-true}"; then
    echo "Telegram start notification skipped: TELEGRAM_NOTIFY_START=${TELEGRAM_NOTIFY_START}"
    exit 0
  fi
fi

# TELEGRAM_CHAT_ID may hold several chats separated by commas (for example
# "123456789,@mychannel,-1001234567890:42"). An optional ":<topic_id>" suffix routes that
# target to a specific forum supergroup topic, overriding TELEGRAM_TOPIC_ID / TELEGRAM_TOPIC_MAP.
# TELEGRAM_TOPIC_MAP maps source keys to topic ids, e.g. "aospa-shadedark=12,evolutionx=34,melt=56".
# Ids are never printed, because the job log can be public.
resolve_topic_from_map() {
  local map_raw="${TELEGRAM_TOPIC_MAP:-}" src_raw="${SOURCE:-}"
  map_raw="${map_raw//$'\r'/}"
  map_raw="${map_raw//$'\n'/,}"
  map_raw="${map_raw//$'\t'/,}"
  [[ -n "${map_raw}" && -n "${src_raw}" ]] || return 0
  local src_lc pair key val
  src_lc="$(trim_ws "${src_raw}")"
  src_lc="${src_lc,,}"
  IFS=',' read -r -a pairs <<< "${map_raw}"
  for pair in "${pairs[@]}"; do
    [[ "${pair}" == *=* ]] || continue
    key="$(trim_ws "${pair%%=*}")"
    val="$(trim_ws "${pair#*=}")"
    if [[ "${key,,}" == "${src_lc}" && "${val}" =~ ^[0-9]+$ ]]; then
      printf '%s\n' "${val}"
      return 0
    fi
  done
}

html_escape() {
  local s="$1"
  s="${s//&/\&amp;}"
  s="${s//</\&lt;}"
  s="${s//>/\&gt;}"
  printf '%s' "${s}"
}

single_line() {
  local s="$1"
  s="${s//$'\r'/ }"
  s="${s//$'\n'/ }"
  printf '%s' "${s}"
}

inline_buttons_enabled="true"
is_false_flag "${TELEGRAM_INLINE_BUTTONS:-true}" && inline_buttons_enabled="false"
send_zip_enabled="true"
is_false_flag "${SEND_ZIP:-true}" && send_zip_enabled="false"
hashtags_enabled="true"
is_false_flag "${TELEGRAM_HASHTAGS:-true}" && hashtags_enabled="false"
auto_pin_enabled="true"
is_false_flag "${TELEGRAM_AUTO_PIN:-true}" && auto_pin_enabled="false"
admin_notify_success_enabled="true"
is_false_flag "${TELEGRAM_ADMIN_NOTIFY_SUCCESS:-true}" && admin_notify_success_enabled="false"

maybe_dm_admin_on_success() {
  [[ -z "${NOTIFY_ONE_CHAT:-}" && "${JOB_STATUS:-unknown}" == "success" ]] || return 0
  [[ -n "${TELEGRAM_ADMIN_CHAT_ID}" && "${admin_notify_success_enabled}" == "true" ]] || return 0
  local -a orig_ids=() admin_ids=()
  mapfile -t orig_ids < <(printf '%s\n' "${ORIGINAL_CHAT_ID}" | tr ',\t\r ' '\n' | sed '/^$/d')
  mapfile -t admin_ids < <(printf '%s\n' "${TELEGRAM_ADMIN_CHAT_ID}" | tr ',\t\r ' '\n' | sed '/^$/d')
  local raw_adm adm_target adm_topic raw_orig orig_base orig_topic dup
  for raw_adm in "${admin_ids[@]}"; do
    adm_target="${raw_adm}"
    adm_topic=""
    if [[ "${raw_adm}" =~ ^([^:]+):([0-9]+)$ ]]; then
      adm_target="${BASH_REMATCH[1]}"
      adm_topic="${BASH_REMATCH[2]}"
    fi
    dup="false"
    for raw_orig in "${orig_ids[@]}"; do
      orig_base="${raw_orig}"
      orig_topic="${default_topic:-}"
      if [[ "${raw_orig}" =~ ^([^:]+):([0-9]+)$ ]]; then
        orig_base="${BASH_REMATCH[1]}"
        orig_topic="${BASH_REMATCH[2]}"
      fi
      if [[ "${orig_base,,}" == "${adm_target,,}" && "${orig_topic}" == "${adm_topic}" ]]; then
        dup="true"
        break
      fi
    done
    [[ "${dup}" == "true" ]] && continue
    echo "Telegram admin DM (success)"
    NOTIFY_ONE_CHAT=1 NOTIFY_ADMIN_DM=1 ROUTED_TO_ADMIN=1 TELEGRAM_ADMIN_CHAT_ID="" TELEGRAM_AUTO_PIN=false SEND_ZIP=false \
      TELEGRAM_CHAT_ID="${adm_target}" TELEGRAM_TOPIC_ID="${adm_topic}" TELEGRAM_THREAD_ID="" TELEGRAM_TOPIC_MAP="" \
      bash "${BASH_SOURCE[0]}" || true
  done
}

mapped_topic="$(resolve_topic_from_map)"
default_topic="${mapped_topic:-${TELEGRAM_TOPIC_ID:-${TELEGRAM_THREAD_ID:-}}}"

if [[ -z "${NOTIFY_ONE_CHAT:-}" && "${TELEGRAM_CHAT_ID}" =~ [,[:space:]] ]]; then
  mapfile -t chat_ids < <(printf '%s\n' "${TELEGRAM_CHAT_ID}" | tr ',\t\r ' '\n' | sed '/^$/d')
  if (( ${#chat_ids[@]} == 0 )); then
    echo "Telegram notification skipped: TELEGRAM_CHAT_ID is empty"
    exit 0
  fi
  n=0
  for raw_id in "${chat_ids[@]}"; do
    n=$((n + 1))
    echo "Telegram chat ${n}"
    chat_target="${raw_id}"
    chat_topic="${default_topic}"
    if [[ "${raw_id}" =~ ^([^:]+):([0-9]+)$ ]]; then
      chat_target="${BASH_REMATCH[1]}"
      chat_topic="${BASH_REMATCH[2]}"
    fi
    NOTIFY_ONE_CHAT=1 NOTIFY_ADMIN_DM="${NOTIFY_ADMIN_DM:-0}" ROUTED_TO_ADMIN="${ROUTED_TO_ADMIN}" PROMOTE_ONLY_ENABLED="${PROMOTE_ONLY_ENABLED}" DEFER_PROMOTE_BUTTON="${DEFER_PROMOTE_BUTTON_ENABLED}" RELEASE_TAG="${RELEASE_TAG}" TELEGRAM_AUTO_PIN="${TELEGRAM_AUTO_PIN:-true}" ORIGINAL_CHAT_ID="${ORIGINAL_CHAT_ID}" TELEGRAM_ADMIN_CHAT_ID="" TELEGRAM_CHAT_ID="${chat_target}" TELEGRAM_TOPIC_ID="${chat_topic}" TELEGRAM_THREAD_ID="" TELEGRAM_TOPIC_MAP="" bash "${BASH_SOURCE[0]}" || true
  done
  maybe_dm_admin_on_success
  exit 0
fi

topic_id="${default_topic}"
if [[ "${TELEGRAM_CHAT_ID}" =~ ^([^:]+):([0-9]+)$ ]]; then
  TELEGRAM_CHAT_ID="${BASH_REMATCH[1]}"
  topic_id="${BASH_REMATCH[2]}"
fi
if [[ -n "${topic_id}" && ! "${topic_id}" =~ ^[0-9]+$ ]]; then
  echo "::warning::Ignoring non-numeric TELEGRAM_TOPIC_ID"
  topic_id=""
fi

# Determine whether GitHub/Hub links are allowed on this destination.
# Public channels/groups (@name or -100...) NEVER receive GitHub/Hub links unless explicitly routed
# via a distinct TELEGRAM_ADMIN_CHAT_ID (or NOTIFY_ADMIN_DM=1).
allow_private_links="false"
if [[ "${NOTIFY_ADMIN_DM:-0}" == "1" ]]; then
  allow_private_links="true"
elif [[ "${JOB_STATUS:-unknown}" != "success" ]]; then
  is_public_channel="false"
  if [[ "${TELEGRAM_CHAT_ID}" == @* || "${TELEGRAM_CHAT_ID}" == -* ]]; then
    is_public_channel="true"
  fi
  if [[ "${ROUTED_TO_ADMIN}" == "1" ]]; then
    # Allow links unless the admin target is identical to a public channel in ORIGINAL_CHAT_ID.
    same_as_public="false"
    if [[ "${is_public_channel}" == "true" && -n "${ORIGINAL_CHAT_ID}" ]]; then
      mapfile -t _orig_check < <(printf '%s\n' "${ORIGINAL_CHAT_ID}" | tr ',\t\r ' '\n' | sed '/^$/d')
      for _oc in "${_orig_check[@]}"; do
        _oc_base="${_oc%%:*}"
        if [[ "${_oc_base,,}" == "${TELEGRAM_CHAT_ID,,}" ]]; then
          same_as_public="true"
          break
        fi
      done
    fi
    [[ "${same_as_public}" == "false" ]] && allow_private_links="true"
  elif [[ "${is_public_channel}" == "false" ]]; then
    # Direct personal DM (positive numeric user ID) with no separate admin chat configured.
    allow_private_links="true"
  fi
fi

case "${JOB_STATUS:-unknown}" in
  started) word="Build started" ;;
  success) word="Build succeeded" ;;
  cancelled) word="Build cancelled" ;;
  *) word="Build failed" ;;
esac

release="${RELEASE_DIR:-release}"
uname_line=""
zip_path=""
zip_name=""
if [[ "${JOB_STATUS:-unknown}" != "started" ]]; then
  uname_line="$(head -n1 "${release}/kernel-release.txt" 2>/dev/null || true)"
  zip_path="$(find "${release}" -maxdepth 1 -name '*.zip' ! -name 'restore-boot-*' -print 2>/dev/null | sort | head -n1)"
  zip_name="${zip_path##*/}"
fi
# The Bot API accepts uploads up to 50 MB. Stay a little below it.
max_zip_bytes="${MAX_ZIP_BYTES:-51380224}"

text="<b>${word}: $(html_escape "$(single_line "${DEVICE:-?}")") / $(html_escape "$(single_line "${SOURCE:-?}")") / $(html_escape "$(single_line "${MANAGER:-?}")")</b>"
[[ -n "${uname_line}" ]] && text+=$'\n'"uname: <code>$(html_escape "$(single_line "${uname_line}")")</code>"
# Started builds report concise run configuration; finished builds omit the run link on success
# (the ZIP is attached) and keep it on failure/cancellation for debugging.
if [[ "${JOB_STATUS:-unknown}" == "started" ]]; then
  wf_line=""
  if [[ -n "${WORKFLOW_NAME:-}" ]]; then
    wf_line="${WORKFLOW_NAME}"
    [[ -n "${RUN_NUMBER:-}" ]] && wf_line+=" (#${RUN_NUMBER})"
  elif [[ -n "${RUN_NUMBER:-}" ]]; then
    wf_line="#${RUN_NUMBER}"
  fi
  [[ -n "${wf_line}" ]] && text+=$'\n'"Workflow: $(html_escape "${wf_line}")"

  cfg_parts=()
  [[ -n "${BUILD_SCOPE:-}" ]] && cfg_parts+=("${BUILD_SCOPE}")
  [[ -n "${LTO:-}" ]] && cfg_parts+=("lto=${LTO}")
  [[ -n "${TOOLCHAIN:-}" ]] && cfg_parts+=("${TOOLCHAIN}")
  if (( ${#cfg_parts[@]} > 0 )); then
    cfg_line="$(printf '%s · ' "${cfg_parts[@]}")"
    cfg_line="${cfg_line% · }"
    text+=$'\n'"Config: $(html_escape "${cfg_line}")"
  fi

  feat_parts=()
  if [[ -n "${SUSFS_CHOICE:-}" && "${SUSFS_CHOICE}" != "none" && "${SUSFS_CHOICE}" != "false" ]]; then
    feat_parts+=("SUSFS=${SUSFS_CHOICE}")
  fi
  if [[ -n "${NOMOUNT_CHOICE:-}" && "${NOMOUNT_CHOICE}" != "none" && "${NOMOUNT_CHOICE}" != "false" ]]; then
    feat_parts+=("NoMount=${NOMOUNT_CHOICE}")
  fi
  if [[ "${ENABLE_DROIDSPACES:-false}" == "true" ]]; then
    feat_parts+=("Droidspaces")
  fi
  if (( ${#feat_parts[@]} > 0 )); then
    feat_line="$(printf '%s · ' "${feat_parts[@]}")"
    feat_line="${feat_line% · }"
    text+=$'\n'"Features: $(html_escape "${feat_line}")"
  fi

  extra_kconfig_line="$(printf '%s' "${EXTRA_KCONFIG:-}" | tr '\r\n' '  ' | sed -E 's/[[:space:]]+/ /g; s/^ //; s/ $//')"
  [[ -n "${extra_kconfig_line}" ]] && text+=$'\n'"Extra Kconfig: $(html_escape "${extra_kconfig_line}")"

  source_ref_line="$(printf '%s' "${SOURCE_REF:-}" | tr '\r\n' '  ' | sed -E 's#(https?://)[^/@[:space:]]+@#\1#g; s/[[:space:]]+/ /g; s/^ //; s/ $//')"
  [[ -n "${source_ref_line}" ]] && text+=$'\n'"Ref: <code>$(html_escape "${source_ref_line}")</code>"

  [[ -n "${TRIGGER_ACTOR:-}" ]] && text+=$'\n'"Trigger: $(html_escape "${TRIGGER_ACTOR}")"

  if [[ "${allow_private_links}" == "true" && "${inline_buttons_enabled}" == "false" && -n "${RUN_URL:-}" ]]; then
    text+=$'\n'"$(html_escape "${RUN_URL}")"
  fi
elif [[ "${JOB_STATUS:-unknown}" != "success" ]]; then
  [[ "${allow_private_links}" == "true" && -n "${RUN_URL:-}" ]] && text+=$'\n'"$(html_escape "${RUN_URL}")"
  if [[ "${JOB_STATUS:-unknown}" != "cancelled" && -s "${release}/build-error-summary.txt" ]]; then
    err_excerpt="$(python3 - "${release}/build-error-summary.txt" 2>/dev/null <<'PY' || true
import sys
from pathlib import Path

try:
    lines = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace").splitlines()
except OSError:
    sys.exit(0)
print("\n".join(line[:140] for line in lines[:5]))
PY
)"
    [[ -n "${err_excerpt}" ]] && text+=$'\n'"Error:"$'\n'"<pre>$(html_escape "${err_excerpt}")</pre>"
  fi
fi

# On success, add the app download page of each selected manager.
has_susfs="false"
has_nomount="false"
has_droidspaces="false"
if [[ "${JOB_STATUS:-unknown}" == "success" ]]; then
  root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  app_lines="$(python3 - "${MANAGERS_JSON:-${root}/config/managers.json}" "${MANAGER:-}" "${release}/manager-version.txt" "${allow_private_links}" 2>/dev/null <<'PY' || true
import html
import json
import sys

try:
    managers = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(0)
names = [n.strip() for n in sys.argv[2].split(",") if n.strip()]
allow_gh_fallback = sys.argv[4].strip() == "true" if len(sys.argv) > 4 else False
# manager-version.txt holds the numeric version printed during the kernel build:
# either one integer or comma-separated key=number pairs.
try:
    raw_versions = open(sys.argv[3]).read().strip()
except OSError:
    raw_versions = ""
versions = {}
for part in raw_versions.split(","):
    key, _, value = part.partition("=")
    val_clean = value.strip()
    if val_clean.isdigit():
        versions[key.strip().lower()] = val_clean
if raw_versions.isdigit() and len(names) == 1:
    versions[names[0].lower()] = raw_versions
for name in names:
    name = name.strip()
    name_lc = name.lower()
    key = next((k for k, v in managers.items() if k.lower() == name_lc or name_lc in [a.lower() for a in v.get("aliases", [])]), None)
    if not key or key == "none":
        continue
    entry = managers[key]
    url = entry.get("apk") or (f"https://github.com/{entry['repo']}/releases" if (allow_gh_fallback and entry.get("repo")) else "")
    version = versions.get(name_lc) or versions.get(key.lower()) or ""
    tag = f" ({version})" if version else ""
    if url:
        disp = html.escape(str(entry.get("display", key)), quote=False)
        safe_url = html.escape(str(url), quote=False)
        print(f"{disp} app: {safe_url}{tag}")
PY
)"
  [[ -n "${app_lines}" ]] && text+=$'\n'"${app_lines}"

  # SUSFS and NoMount as recorded by the build. A missing or empty file adds nothing.
  susfs_version=""
  [[ -r "${release}/susfs-version.txt" ]] && susfs_version="$(sed -n 's/.*"\([^"]*\)".*/\1/p' "${release}/susfs-version.txt" 2>/dev/null | head -n 1 || true)"
  susfs_commit=""
  [[ -r "${release}/susfs-commit.txt" ]] && susfs_commit="$(tr -d '[:space:]' < "${release}/susfs-commit.txt" || true)"
  if [[ -n "${susfs_version}" || -n "${susfs_commit}" ]]; then
    has_susfs="true"
    susfs_line="SUSFS: ${susfs_version:-unknown}"
    [[ ${#susfs_commit} -ge 8 ]] && susfs_line+=" (${susfs_commit:0:8})"
    text+=$'\n'"$(html_escape "${susfs_line}")"
  fi
  ksu_susfs_version=""
  [[ -r "${release}/manager-susfs-version.txt" ]] && ksu_susfs_version="$(tr -d '[:space:]' < "${release}/manager-susfs-version.txt" || true)"
  if [[ ! "${ksu_susfs_version}" =~ ^[0-9]+$ && -r "${release}/manager-version.txt" ]]; then
    ksu_susfs_version="$(tr ',' '\n' < "${release}/manager-version.txt" | sed -n 's/^[[:space:]]*kernelsu-susfs=\([0-9][0-9]*\)[[:space:]]*$/\1/p' | head -n 1 || true)"
  fi
  if [[ "${ksu_susfs_version}" =~ ^[0-9]+$ ]]; then
    text+=$'\n'"KernelSU (+SUSFS pin): ${ksu_susfs_version}"
  fi
  nomount_ref=""
  nomount_sha=""
  if [[ -r "${release}/nomount-version.txt" ]]; then
    read -r nomount_ref nomount_sha < "${release}/nomount-version.txt" || true
  fi
  if [[ -n "${nomount_ref}" ]]; then
    has_nomount="true"
    nomount_line="NoMount: ${nomount_ref}"
    [[ ${#nomount_sha} -ge 8 ]] && nomount_line+=" (${nomount_sha:0:8})"
    text+=$'\n'"$(html_escape "${nomount_line}")"
  fi
  droidspaces_tag=""
  [[ -r "${release}/droidspaces-version.txt" ]] && droidspaces_tag="$(tr -d '[:space:]' < "${release}/droidspaces-version.txt" || true)"
  if [[ -n "${droidspaces_tag}" ]]; then
    has_droidspaces="true"
    text+=$'\n'"Droidspaces: $(html_escape "${droidspaces_tag}")"
  fi
  extra_kconfig_line="$(printf '%s' "${EXTRA_KCONFIG:-}" | tr '\r\n' '  ' | sed -E 's/[[:space:]]+/ /g; s/^ //; s/ $//')"
  if [[ -n "${extra_kconfig_line}" ]]; then
    extra_kconfig_status="$(head -n1 "${release}/extra-kconfig-status.txt" 2>/dev/null | tr -d '\r' || true)"
    if [[ -n "${extra_kconfig_status}" ]]; then
      text+=$'\n'"Extra Kconfig: $(html_escape "${extra_kconfig_line}") ($(html_escape "${extra_kconfig_status}"))"
    else
      text+=$'\n'"Extra Kconfig: $(html_escape "${extra_kconfig_line}")"
    fi
  fi
  if [[ -s "${release}/custom-patches.txt" ]]; then
    patches_summary="$(python3 - "${release}/custom-patches.txt" 2>/dev/null <<'PY' || true
import sys
from pathlib import Path

items = [Path(line.strip()).name for line in Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
if items:
    shown = ", ".join(items[:3])
    if len(items) > 3:
        shown += f" (+{len(items) - 3} more)"
    print(shown)
PY
)"
    [[ -n "${patches_summary}" ]] && text+=$'\n'"Patches: $(html_escape "${patches_summary}")"
  fi
  if [[ -s "${release}/build-stats.json" ]]; then
    build_stats_summary="$(python3 - "${release}/build-stats.json" 2>/dev/null <<'PY' || true
import json
import sys

try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(0)
summary = str(data.get("summary") or "").replace("`", "").strip()
if summary:
    print(summary)
PY
)"
    [[ -n "${build_stats_summary}" ]] && text+=$'\n'"Build: $(html_escape "${build_stats_summary}")"
  fi

  # An image-menu ZIP asks for the manager when it is flashed, so say how it works.
  if [[ "${BUILD_SCOPE:-}" == "image-menu" ]]; then
    text+=$'\n\n'"Install: flash this ZIP in recovery or a flasher app. Vol+ picks the manager shown, Vol- moves to the next, and if SUSFS is offered Vol+ adds it. No key within 20 s, or No to all, installs the plain kernel. The current boot image is backed up to /sdcard on first flash."
  fi

  hashtag_line=""
  if [[ "${hashtags_enabled}" == "true" ]]; then
    hashtag_line="$(python3 - "${DEVICE:-}" "${SOURCE:-}" "${MANAGER:-}" "${BUILD_SCOPE:-}" "${has_susfs}" "${has_nomount}" "${has_droidspaces}" "${EXTRA_KCONFIG:-}" "${MANAGERS_JSON:-${root}/config/managers.json}" 2>/dev/null <<'PY' || true
import json
import re
import sys
from pathlib import Path

device, source, manager, scope, has_susfs, has_nomount, has_ds, extra_kc, managers_json_path = sys.argv[1:10]

def clean(tok: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "", tok.lower().replace("-", "_"))

def split_kconfig_tokens(raw: str) -> list[str]:
    tokens: list[str] = []
    buf: list[str] = []
    in_quotes = False
    for ch in raw.strip():
        if ch == '"':
            in_quotes = not in_quotes
            buf.append(ch)
        elif not in_quotes and ch in ", \t\r\n":
            if buf:
                tokens.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
    if buf:
        tokens.append("".join(buf))
    return tokens

tags: list[str] = []
def add(tag: str) -> None:
    t = clean(tag)
    if t and not t[0].isdigit() and f"#{t}" not in tags:
        tags.append(f"#{t}")

if device:
    add(device)

src_map = {
    "aospa-shadedark": ["aospa"],
    "evolutionx": ["evox"],
    "pixelos": ["pixelos"],
    "lineage": ["lineage"],
    "crdroid": ["crdroid"],
    "infinityx": ["infinityx"],
    "lunaris": ["lunaris"],
    "melt": ["melt", "hyperos"],
    "bouquet": ["bouquet"],
}
src_key = source.strip().lower()
for t in src_map.get(src_key, [src_key] if src_key else []):
    add(t)

mgr_map = {
    "kernelsu": "ksu",
    "ksu": "ksu",
    "kernelsu-next": "ksunext",
    "sukisu-nova": "sukisu",
    "bakasu": "bakasu",
}
mgr_cfg = Path(managers_json_path) if managers_json_path else Path("config/managers.json")
if mgr_cfg.is_file():
    try:
        for k, entry in json.loads(mgr_cfg.read_text(encoding="utf-8")).items():
            if k == "none":
                continue
            tag_val = mgr_map.get(k, k.replace("-", ""))
            mgr_map.setdefault(k, tag_val)
            for al in entry.get("aliases") or []:
                mgr_map.setdefault(str(al).strip().lower(), tag_val)
    except Exception:
        pass
for m in re.split(r"[,\s]+", manager.strip()):
    mk = m.strip().lower()
    if mk in mgr_map:
        add(mgr_map[mk])

if scope.strip().lower() == "image-menu":
    add("menu")
if has_susfs == "true":
    add("susfs")
if has_nomount == "true":
    add("nomount")
if has_ds == "true":
    add("droidspaces")

kc_added = 0
for tok in split_kconfig_tokens(extra_kc):
    if not tok or "=" in tok:
        continue
    t = clean(tok)
    if 2 <= len(t) <= 16 and not t.startswith("config_"):
        before = len(tags)
        add(t)
        if len(tags) > before:
            kc_added += 1
            if kc_added >= 3:
                break

if tags:
    print(" ".join(tags))
PY
)"
  fi
fi

reply_markup_json=""
if [[ "${inline_buttons_enabled}" == "true" && "${allow_private_links}" == "true" ]]; then
  reply_markup_json="$(python3 - "${JOB_STATUS:-unknown}" "${REPO_URL:-}" "${RUN_URL:-}" "${OTA_URL:-}" "${KERNEL_HUB_URL:-}" "${NOTIFY_ADMIN_DM:-0}" "${PROMOTE_ONLY_ENABLED:-false}" "${RELEASE_TAG:-}" "${QUALITY_GATE_PASSED:-true}" "${DEFER_PROMOTE_BUTTON_ENABLED:-false}" 2>/dev/null <<'PY' || true
import json
import re
import sys

status, repo_url, run_url, ota_url, hub_url, admin_dm, promote_only, release_tag, qgate_passed, defer_promote = [
    s.strip() for s in sys.argv[1:11]
]

def is_https(u: str) -> bool:
    return u.startswith("https://") and len(u) > 10 and " " not in u

rows: list[list[dict[str, str]]] = []
row: list[dict[str, str]] = []
if status == "success":
    # Keep public channel captions free of GitHub/Hub links; attach buttons only in private admin DMs.
    if admin_dm == "1":
        if (
            promote_only == "true"
            and defer_promote != "true"
            and qgate_passed != "false"
            and release_tag
            and release_tag != "melt-seed"
            and re.fullmatch(r"[A-Za-z0-9._-]+", release_tag)
            and len(f"promote:ask:{release_tag}".encode("utf-8")) <= 64
        ):
            rows.append([{"text": "Promote to Public", "callback_data": f"promote:ask:{release_tag}"}])
        if is_https(repo_url):
            row.append({"text": "Releases", "url": repo_url.rstrip("/") + "/releases"})
        if is_https(run_url):
            row.append({"text": "Run Logs", "url": run_url})
        if is_https(ota_url):
            row.append({"text": "OTA", "url": ota_url})
        if is_https(hub_url):
            row.append({"text": "Hub", "url": hub_url})
elif status == "started":
    if is_https(run_url):
        row.append({"text": "Run Logs", "url": run_url})
    if is_https(hub_url):
        row.append({"text": "Hub", "url": hub_url})
else:
    if is_https(run_url):
        row.append({"text": "Run Logs", "url": run_url})

if row:
    rows.append(row)
if rows:
    print(json.dumps({"inline_keyboard": rows}, separators=(",", ":")))
PY
)"
fi

resp_file="$(mktemp)"
trap 'rm -f "${resp_file}"' EXIT

# The token goes through curl's config on stdin so it never appears in the process list.
api() {
  printf 'url = "https://api.telegram.org/bot%s/%s"\n' "${TELEGRAM_BOT_TOKEN}" "$1"
}

extract_message_id() {
  [[ -s "${resp_file}" ]] || return 0
  python3 - "${resp_file}" 2>/dev/null <<'PY' || true
import json
import sys

try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(0)
if isinstance(data, dict) and data.get("ok") is True:
    res = data.get("result")
    if isinstance(res, dict) and isinstance(res.get("message_id"), int):
        print(res["message_id"])
PY
}

maybe_pin_last_message() {
  [[ "${JOB_STATUS:-unknown}" == "success" ]] || return 0
  if [[ "${auto_pin_enabled}" == "false" ]]; then
    return 0
  fi
  local msg_id
  msg_id="$(extract_message_id)"
  [[ -n "${msg_id}" && "${msg_id}" =~ ^[0-9]+$ ]] || return 0
  if curl -fsS --max-time 15 --config - \
    --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" \
    --data-urlencode "message_id=${msg_id}" \
    --data-urlencode "disable_notification=true" \
    <<< "$(api pinChatMessage)" > /dev/null; then
    echo "Telegram message pinned (${msg_id})"
  else
    echo "::warning::Telegram auto-pin failed (ensure bot has 'Pin Messages' permission)"
  fi
}

truncate_html_text() {
  local raw="$1" limit="$2"
  python3 - "${raw}" "${limit}" <<'PY'
import json
import re
import sys
from pathlib import Path

text = sys.argv[1]
limit = int(sys.argv[2])

def utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2

if utf16_len(text) <= limit:
    sys.stdout.write(text)
    sys.exit(0)

# Drop lines from the bottom until within limit, closing any open <pre> block cleanly.
lines = text.splitlines()
kept: list[str] = []
for line in lines:
    cand = "\n".join([*kept, line]) if kept else line
    if utf16_len(cand) <= limit - 10:
        kept.append(line)
    else:
        break
out = "\n".join(kept)
if out.count("<pre>") > out.count("</pre>"):
    out += "</pre>"
if not out:
    # Last resort: strip HTML tags and hard-truncate by UTF-16 code units without slicing HTML entities.
    plain = re.sub(r"<[^>]+>", "", text)
    acc: list[str] = []
    used = 0
    for ch in plain:
        w = utf16_len(ch)
        if used + w > limit:
            break
        acc.append(ch)
        used += w
    out = re.sub(r"&[A-Za-z0-9#]{0,10}$", "", "".join(acc))
sys.stdout.write(out)
PY
}

send_message() {
  local extra_args=() msg_text
  msg_text="$(truncate_html_text "${text}" 4090)"
  if [[ -n "${topic_id}" ]]; then
    extra_args+=(--data-urlencode "message_thread_id=${topic_id}")
  fi
  if [[ -n "${reply_markup_json}" ]]; then
    extra_args+=(--data-urlencode "reply_markup=${reply_markup_json}")
  fi
  : > "${resp_file}"
  curl -fsS --max-time 20 --config - \
    --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" \
    --data-urlencode "parse_mode=HTML" \
    "${extra_args[@]}" \
    --data-urlencode "text=${msg_text}" \
    --data-urlencode "disable_web_page_preview=true" \
    -o "${resp_file}" \
    <<< "$(api sendMessage)"
}

build_safe_caption() {
  local base_text="$1" footer_text="$2" max_len=1020
  python3 - "${base_text}" "${footer_text}" "${max_len}" <<'PY'
import json
import re
import sys
from pathlib import Path

base_text, footer_text, limit_raw = sys.argv[1], sys.argv[2], int(sys.argv[3])

def utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2

full = f"{base_text}\n{footer_text}" if footer_text else base_text
if utf16_len(full) <= limit_raw:
    sys.stdout.write(full)
    sys.exit(0)

# Drop lines from the bottom of base_text before appending reserved footer lines
# (hashtags + sha256) using UTF-16 code units so Telegram never rejects with CAPTION_TOO_LONG.
footer_cost = (utf16_len(footer_text) + 1) if footer_text else 0
budget = limit_raw - footer_cost

def hard_trunc(s: str, lim: int) -> str:
    plain = re.sub(r"<[^>]+>", "", s)
    acc: list[str] = []
    used = 0
    for ch in plain:
        w = utf16_len(ch)
        if used + w > lim:
            break
        acc.append(ch)
        used += w
    return re.sub(r"&[A-Za-z0-9#]{0,10}$", "", "".join(acc))

if budget < 64:
    sys.stdout.write(hard_trunc(full, limit_raw))
    sys.exit(0)

kept: list[str] = []
used = 0
for line in base_text.splitlines():
    cost = utf16_len(line) + (1 if kept else 0)
    if not kept and cost > budget:
        kept.append(hard_trunc(line, budget))
        break
    if used + cost <= budget:
        kept.append(line)
        used += cost
    else:
        break

out = "\n".join(kept)
if out.count("<pre>") > out.count("</pre>"):
    out += "</pre>"
if footer_text:
    out = f"{out}\n{footer_text}" if out else footer_text
sys.stdout.write(out)
PY
}

sum_line=""
if [[ "${JOB_STATUS:-unknown}" == "success" && -n "${zip_path}" && -f "${zip_path}.sha256" ]]; then
  zip_sum="$(awk '{print $1; exit}' "${zip_path}.sha256")"
  [[ -n "${zip_sum}" ]] && sum_line="sha256: <code>$(html_escape "${zip_sum}")</code>"
fi

footer_lines=""
[[ -n "${hashtag_line:-}" ]] && footer_lines="${hashtag_line}"
if [[ -n "${sum_line}" ]]; then
  footer_lines="${footer_lines:+${footer_lines}$'\n'}${sum_line}"
fi

send_document() {
  local caption="" extra_args=()
  caption="$(build_safe_caption "${text}" "${footer_lines}")"
  if [[ -n "${topic_id}" ]]; then
    extra_args+=(--form-string "message_thread_id=${topic_id}")
  fi
  if [[ -n "${reply_markup_json}" ]]; then
    extra_args+=(--form-string "reply_markup=${reply_markup_json}")
  fi
  : > "${resp_file}"
  # --form-string keeps a caption that starts with @ or < from being read as a file or a value.
  # HTTP/1.1 and no Expect header avoid stalled large uploads. A stalled transfer is dropped after
  # 90 seconds below 10 KB/s instead of waiting for the full time limit. The stats line holds no secret.
  curl -fsS --http1.1 -H 'Expect:' --connect-timeout 20 --max-time 420 \
    --speed-limit 10240 --speed-time 90 --config - \
    --form-string "chat_id=${TELEGRAM_CHAT_ID}" \
    --form-string "parse_mode=HTML" \
    "${extra_args[@]}" \
    --form-string "caption=${caption}" \
    -F "document=@\"${zip_path}\"" \
    -o "${resp_file}" \
    --write-out 'Telegram upload: http=%{http_code} sent=%{size_upload}B speed=%{speed_upload}B/s time=%{time_total}s\n' \
    <<< "$(api sendDocument)"
}

if [[ "${NOTIFY_ADMIN_DM:-0}" == "1" ]]; then
  if [[ "${PROMOTE_ONLY_ENABLED}" == "true" && -n "${RELEASE_TAG}" ]]; then
    if [[ "${DEFER_PROMOTE_BUTTON_ENABLED}" == "true" ]]; then
      text+=$'\n'"Release: <code>$(html_escape "${RELEASE_TAG}")</code> (draft pending — Promote button arrives once release is published)"
    else
      text+=$'\n'"Release: <code>$(html_escape "${RELEASE_TAG}")</code> (draft, admin preview)"
    fi
  fi
  if [[ -s "${release}/regression-guard.txt" ]]; then
    rg_excerpt="$(python3 - "${release}/regression-guard.txt" 2>/dev/null <<'PY' || true
import sys
from pathlib import Path

try:
    lines = [line.strip()[:160] for line in Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
except OSError:
    sys.exit(0)
if lines:
    print("\n".join(lines[:6]))
PY
)"
    if [[ -n "${rg_excerpt}" ]]; then
      text+=$'\n'"$(html_escape "${rg_excerpt}")"
    fi
  fi
  if [[ -s "${release}/autofix-report.txt" ]]; then
    af_excerpt="$(python3 - "${release}/autofix-report.txt" 2>/dev/null <<'PY' || true
import sys
from pathlib import Path

try:
    lines = [line.strip()[:160] for line in Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
except OSError:
    sys.exit(0)
if lines:
    print("\n".join(f"Auto-fix: {ln}" for ln in lines[:4]))
PY
)"
    if [[ -n "${af_excerpt}" ]]; then
      text+=$'\n'"$(html_escape "${af_excerpt}")"
    fi
  fi
  if [[ -s "${release}/quality-gate.txt" ]]; then
    qg_excerpt="$(python3 - "${release}/quality-gate.txt" 2>/dev/null <<'PY' || true
import sys
from pathlib import Path

try:
    lines = [line.strip()[:160] for line in Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
except OSError:
    sys.exit(0)
if lines:
    print("\n".join(lines[:6]))
PY
)"
    if [[ -n "${qg_excerpt}" ]]; then
      text+=$'\n'"$(html_escape "${qg_excerpt}")"
    fi
  fi
fi

if [[ "${JOB_STATUS:-unknown}" == "success" && "${send_zip_enabled}" == "true" && -s "${zip_path}" ]]; then
  size="$(stat -c%s "${zip_path}")"
  if (( size <= max_zip_bytes )); then
    if send_document; then
      echo "Telegram notification sent with ${zip_name}"
      maybe_pin_last_message
      maybe_dm_admin_on_success
      exit 0
    fi
    echo "::warning::Telegram zip upload failed; sending the text message instead"
  else
    text+=$'\n'"The zip is $(( size / 1048576 )) MB, too large for Telegram."
  fi
fi

if [[ "${NOTIFY_ADMIN_DM:-0}" == "1" ]]; then
  if [[ -n "${zip_name}" && -s "${zip_path}" ]]; then
    dm_mib="$(awk -v b="$(stat -c%s "${zip_path}")" 'BEGIN { printf "%.1f MiB", b / 1048576 }')"
    text+=$'\n'"ZIP: <code>$(html_escape "${zip_name}")</code> (${dm_mib})"
  fi
  if [[ "${inline_buttons_enabled}" == "false" && -n "${RUN_URL:-}" ]]; then
    text+=$'\n'"$(html_escape "${RUN_URL}")"
  fi
fi

[[ -n "${footer_lines}" ]] && text+=$'\n'"${footer_lines}"

if send_message; then
  echo "Telegram notification sent"
  maybe_pin_last_message
else
  echo "::warning::Telegram notification failed"
fi
maybe_dm_admin_on_success
exit 0
