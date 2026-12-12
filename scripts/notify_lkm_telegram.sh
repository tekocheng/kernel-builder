#!/usr/bin/env bash
# Minimalist zero-emoji English Telegram notifier for AOSPA Marble LKM builds.
# - Public channel (TELEGRAM_CHAT_ID): receives ONLY finished successful LKM files with zero GitHub links.
# - Admin chat (TELEGRAM_ADMIN_CHAT_ID): receives failures, cancellations, and concise success DMs with run URL.
set -uo pipefail

trim_ws() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "$s"
}

is_false_flag() {
  local v
  v="$(trim_ws "${1:-}")"
  v="${v,,}"
  [[ "$v" == "false" || "$v" == "0" || "$v" == "no" ]]
}

is_true_flag() {
  local v
  v="$(trim_ws "${1:-}")"
  v="${v,,}"
  [[ "$v" == "true" || "$v" == "1" || "$v" == "yes" ]]
}

html_escape() {
  local s="$1"
  s="${s//&/&amp;}"
  s="${s//</&lt;}"
  s="${s//>/&gt;}"
  printf '%s' "$s"
}

TELEGRAM_BOT_TOKEN="$(trim_ws "${TELEGRAM_BOT_TOKEN:-}")"
TELEGRAM_CHAT_ID="$(trim_ws "${TELEGRAM_CHAT_ID:-}")"
TELEGRAM_ADMIN_CHAT_ID="$(trim_ws "${TELEGRAM_ADMIN_CHAT_ID:-}")"
TELEGRAM_TOPIC_ID="$(trim_ws "${TELEGRAM_TOPIC_ID:-}")"
RELEASE_TAG="$(trim_ws "${RELEASE_TAG:-}")"
JOB_STATUS="${JOB_STATUS:-unknown}"
promote_only_enabled="false"
if is_true_flag "${TELEGRAM_PROMOTE_ONLY:-false}" || is_true_flag "${DRAFT_RELEASE:-false}"; then
  promote_only_enabled="true"
fi
auto_pin_enabled="true"
is_false_flag "${TELEGRAM_AUTO_PIN:-true}" && auto_pin_enabled="false"
[[ "${promote_only_enabled}" == "true" ]] && auto_pin_enabled="false"

if [[ -z "$TELEGRAM_BOT_TOKEN" ]]; then
  echo "Telegram notification skipped: TELEGRAM_BOT_TOKEN is not set"
  exit 0
fi

resp_file="$(mktemp)"
trap 'rm -f "${resp_file}"' EXIT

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

tg_pin_message() {
  local chat_id="$1" msg_id="$2"
  [[ "${JOB_STATUS}" == "success" && "${auto_pin_enabled}" == "true" ]] || return 0
  [[ -n "${msg_id}" && "${msg_id}" =~ ^[0-9]+$ ]] || return 0
  if curl -fsS --max-time 15 --config - \
    --data-urlencode "chat_id=${chat_id}" \
    --data-urlencode "message_id=${msg_id}" \
    --data-urlencode "disable_notification=true" \
    <<< "$(api pinChatMessage)" >/dev/null; then
    echo "Telegram message pinned (${msg_id})"
  else
    echo "::warning::Telegram auto-pin failed (ensure bot has 'Pin Messages' permission)"
  fi
}

LAST_SENT_MSG_ID=""

tg_send_text() {
  local chat_id="$1" topic_id="$2" msg="$3" markup="${4:-}"
  local -a args=(
    -fsS --max-time 25 --retry 2 --config -
    --form-string "chat_id=${chat_id}"
    --form-string "parse_mode=HTML"
    --form-string "disable_web_page_preview=true"
    --form-string "text=${msg}"
    -o "${resp_file}"
  )
  [[ -n "$topic_id" ]] && args+=(--form-string "message_thread_id=${topic_id}")
  [[ -n "$markup" ]] && args+=(--form-string "reply_markup=${markup}")
  : > "${resp_file}"
  if curl "${args[@]}" <<< "$(api sendMessage)" >/dev/null; then
    local mid
    mid="$(extract_message_id)"
    if [[ -n "$mid" ]]; then
      LAST_SENT_MSG_ID="$mid"
    fi
  else
    echo "::warning::Telegram sendMessage failed for target"
  fi
}

tg_send_doc() {
  local chat_id="$1" topic_id="$2" file_path="$3" caption="$4" markup="${5:-}"
  local -a args=(
    -fsS --max-time 120 --retry 2 --config -
    --form-string "chat_id=${chat_id}"
    --form-string "parse_mode=HTML"
    -F "document=@\"${file_path}\""
    --form-string "caption=${caption}"
    -o "${resp_file}"
  )
  [[ -n "$topic_id" ]] && args+=(--form-string "message_thread_id=${topic_id}")
  [[ -n "$markup" ]] && args+=(--form-string "reply_markup=${markup}")
  : > "${resp_file}"
  if curl "${args[@]}" <<< "$(api sendDocument)" >/dev/null; then
    local mid
    mid="$(extract_message_id)"
    if [[ -n "$mid" ]]; then
      LAST_SENT_MSG_ID="$mid"
    fi
  else
    echo "::warning::Telegram sendDocument failed for $(basename "$file_path")"
  fi
}

TARGET_CHAT=""
TARGET_TOPIC=""

parse_target() {
  local raw="$1" default_topic="${2:-}"
  TARGET_CHAT="$raw"
  TARGET_TOPIC="$default_topic"
  if [[ "$raw" =~ ^([^:]+):([0-9]+)$ ]]; then
    TARGET_CHAT="${BASH_REMATCH[1]}"
    TARGET_TOPIC="${BASH_REMATCH[2]}"
  fi
}

SOURCE_BRANCH="${SOURCE_BRANCH:-calcite}"
KSU_VARIANT="${KSU_VARIANT:-KernelSU-Official}"
INCLUDE_KSU="${INCLUDE_KSU:-true}"
INCLUDE_NOMOUNT="${INCLUDE_NOMOUNT:-true}"
KSU_VERSION="${KSU_VERSION:-}"
LKM_VERMAGIC="${LKM_VERMAGIC:-}"
NOMOUNT_TAG="${NOMOUNT_TAG:-${NOMOUNT_RELEASE_TAG:-}}"
NOMOUNT_KO_PATH="${NOMOUNT_KO_PATH:-}"
KSU_BUNDLE_ZIP="${KSU_BUNDLE_ZIP:-}"
NOMOUNT_ZIP_PATH="${NOMOUNT_ZIP_PATH:-}"
RELEASE_META_JSON="$(trim_ws "${RELEASE_META_JSON:-}")"
RELEASE_ASSETS_DIR="$(trim_ws "${RELEASE_ASSETS_DIR:-release-assets}")"
STAGE_LABEL="${STAGE_LABEL:-Build}"
SEND_ZIP="${SEND_ZIP:-true}"
SEND_NOMOUNT_ZIP="${SEND_NOMOUNT_ZIP:-true}"
RUN_NUMBER="${RUN_NUMBER:-0}"
RUN_URL="${RUN_URL:-}"
ERROR_EXCERPT="${ERROR_EXCERPT:-}"

# Non-success alerts go strictly to TELEGRAM_ADMIN_CHAT_ID (never public channel).
if [[ "$JOB_STATUS" != "success" ]]; then
  if [[ -z "$TELEGRAM_ADMIN_CHAT_ID" ]]; then
    echo "Skipping non-success Telegram alert: TELEGRAM_ADMIN_CHAT_ID is not set"
    exit 0
  fi
  status_label="${STAGE_LABEL} Failed"
  [[ "$JOB_STATUS" == "cancelled" ]] && status_label="${STAGE_LABEL} Cancelled"
  admin_msg="<b>AOSPA LKM — ${status_label}</b>"$'\n'
  admin_msg+="Device: marble | Branch: $(html_escape "$SOURCE_BRANCH") | Variant: $(html_escape "$KSU_VARIANT")"$'\n'
  admin_msg+="Run: #$(html_escape "$RUN_NUMBER")"
  if [[ -n "$ERROR_EXCERPT" ]]; then
    admin_msg+=$'\n'"Error: <code>$(html_escape "${ERROR_EXCERPT:0:300}")</code>"
  fi
  if [[ -n "$RUN_URL" ]]; then
    admin_msg+=$'\n'"Log: $(html_escape "$RUN_URL")"
  fi
  mapfile -t adm_ids < <(printf '%s\n' "$TELEGRAM_ADMIN_CHAT_ID" | tr ',\t\r ' '\n' | sed '/^$/d')
  for raw_id in "${adm_ids[@]}"; do
    parse_target "$raw_id" ""
    tg_send_text "$TARGET_CHAT" "$TARGET_TOPIC" "$admin_msg"
  done
  exit 0
fi

# Collect delivery items as unit-separator (\x1f) records: mode<US>variant<US>version<US>file_path
US=$'\x1f'
declare -a DELIVERY_ITEMS=()
declare -a VARIANT_LABELS=()

if [[ -n "$RELEASE_META_JSON" && -s "$RELEASE_META_JSON" ]]; then
  meta_env="$(mktemp)"
  meta_items="$(mktemp)"
  python3 - "$RELEASE_META_JSON" "$RELEASE_ASSETS_DIR" "$meta_env" "$meta_items" <<'PY'
import json
import shlex
import sys
from pathlib import Path

meta_path, assets_dir, env_out, items_out = sys.argv[1:5]
data = json.loads(Path(meta_path).read_text(encoding="utf-8"))
assets_root = Path(assets_dir)
us = "\x1f"

env_vals = {
    "META_SOURCE_BRANCH": str(data.get("source_branch") or ""),
    "META_VERMAGIC": str(data.get("vermagic") or ""),
    "META_NOMOUNT_TAG": str(data.get("nomount_tag") or ""),
    "META_NOMOUNT_KO_PATH": str(data.get("nomount_ko_path") or ""),
}
Path(env_out).write_text(
    "\n".join(f"{k}={shlex.quote(v)}" for k, v in env_vals.items()) + "\n",
    encoding="utf-8",
)

rows = []
for entry in data.get("variants") or []:
    if not isinstance(entry, dict):
        continue
    variant = str(entry.get("variant") or "").replace(us, " ").strip()
    version = str(entry.get("version") or "").replace(us, " ").strip()
    bundle = str(entry.get("bundle") or "").strip()
    bundle_path = str(assets_root / bundle) if bundle else ""
    rows.append(us.join(("ksu", variant, version, bundle_path)))

nm_zip = str(data.get("nomount_zip") or "").strip()
if nm_zip:
    rows.append(us.join(("nomount", "", "", str(assets_root / nm_zip))))

Path(items_out).write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
PY
  META_SOURCE_BRANCH=""
  META_VERMAGIC=""
  META_NOMOUNT_TAG=""
  META_NOMOUNT_KO_PATH=""
  # shellcheck disable=SC1090
  source "$meta_env"
  [[ -z "$SOURCE_BRANCH" && -n "$META_SOURCE_BRANCH" ]] && SOURCE_BRANCH="$META_SOURCE_BRANCH"
  [[ -z "$LKM_VERMAGIC" && -n "$META_VERMAGIC" ]] && LKM_VERMAGIC="$META_VERMAGIC"
  [[ -z "$NOMOUNT_TAG" && -n "$META_NOMOUNT_TAG" ]] && NOMOUNT_TAG="$META_NOMOUNT_TAG"
  [[ -z "$NOMOUNT_KO_PATH" && -n "$META_NOMOUNT_KO_PATH" ]] && NOMOUNT_KO_PATH="$META_NOMOUNT_KO_PATH"
  while IFS= read -r row; do
    [[ -n "$row" ]] || continue
    IFS="$US" read -r r_mode r_var r_ver _ <<< "$row"
    if [[ "$r_mode" == "nomount" ]]; then
      if is_false_flag "$INCLUDE_NOMOUNT" || is_false_flag "$SEND_NOMOUNT_ZIP"; then
        continue
      fi
    elif [[ "$r_mode" == "ksu" && -n "$r_var" ]]; then
      if [[ "$r_ver" =~ ^[0-9]+$ ]]; then
        VARIANT_LABELS+=("${r_var} (${r_ver})")
      else
        VARIANT_LABELS+=("${r_var}")
      fi
    fi
    DELIVERY_ITEMS+=("$row")
  done < "$meta_items"
  rm -f "$meta_env" "$meta_items"
else
  if [[ "$INCLUDE_KSU" == "true" ]]; then
    DELIVERY_ITEMS+=("ksu${US}${KSU_VARIANT}${US}${KSU_VERSION}${US}${KSU_BUNDLE_ZIP}")
    if [[ "$KSU_VERSION" =~ ^[0-9]+$ ]]; then
      VARIANT_LABELS+=("${KSU_VARIANT} (${KSU_VERSION})")
    else
      VARIANT_LABELS+=("${KSU_VARIANT}")
    fi
  fi
  if [[ "$INCLUDE_NOMOUNT" == "true" ]] && ! is_false_flag "$SEND_NOMOUNT_ZIP"; then
    DELIVERY_ITEMS+=("nomount${US}${US}${US}${NOMOUNT_ZIP_PATH}")
  fi
fi

vermagic_short=""
if [[ -n "$LKM_VERMAGIC" ]]; then
  vermagic_short="$(printf '%s' "$LKM_VERMAGIC" | awk '{print $1}')"
fi

# Public channel caption (strictly zero emojis and zero GitHub links).
build_public_caption() {
  local mode="$1" file_path="$2" variant="${3:-$KSU_VARIANT}" raw_ver="${4:-$KSU_VERSION}"
  local sha_short="" cap="" clean_ver=""
  if [[ -n "$file_path" && -s "$file_path" ]]; then
    sha_short="$(sha256sum "$file_path" | awk '{print substr($1, 1, 12)}')"
  fi
  # Keep numeric version code only; never expose git hashes as manager version.
  if [[ "$raw_ver" =~ ^[0-9]+$ ]]; then
    clean_ver="$raw_ver"
  fi
  if [[ "$mode" == "nomount" ]]; then
    cap="<b>AOSPA Marble — NoMount LKM</b>"$'\n'
    cap+="Branch: <code>$(html_escape "$SOURCE_BRANCH")</code>"
    [[ -n "$NOMOUNT_TAG" ]] && cap+=" | NoMount: <code>$(html_escape "$NOMOUNT_TAG")</code>"
    cap+=$'\n'
    [[ -n "$vermagic_short" ]] && cap+="Vermagic: <code>$(html_escape "$vermagic_short")</code>"$'\n'
    [[ -n "$NOMOUNT_KO_PATH" ]] && cap+="Module: <code>$(html_escape "$NOMOUNT_KO_PATH")</code>"$'\n'
    [[ -n "$sha_short" ]] && cap+="SHA-256: <code>${sha_short}</code>"$'\n'
    cap+="Install: Flash in KernelSU Manager (Modules) and reboot."$'\n'
    cap+="#marble #aospa #lkm #nomount"
  else
    cap="<b>AOSPA Marble — KernelSU LKM</b>"$'\n'
    cap+="Branch: <code>$(html_escape "$SOURCE_BRANCH")</code> | Variant: <code>$(html_escape "$variant")</code>"
    [[ -n "$clean_ver" ]] && cap+=" (<code>${clean_ver}</code>)"
    cap+=$'\n'
    [[ -n "$vermagic_short" ]] && cap+="Vermagic: <code>$(html_escape "$vermagic_short")</code>"$'\n'
    [[ -n "$sha_short" ]] && cap+="SHA-256: <code>${sha_short}</code>"$'\n'
    cap+="Install: Extract kernelsu.ko and patch init_boot.img."$'\n'
    cap+="#marble #aospa #lkm #kernelsu"
  fi
  printf '%s' "$cap"
}

promote_markup=""
if [[ "${promote_only_enabled}" == "true" ]]; then
  if [[ -z "${TELEGRAM_ADMIN_CHAT_ID}" ]]; then
    echo "::warning::Promote-only/draft AOSPA LKM build skipped Telegram upload: TELEGRAM_ADMIN_CHAT_ID is not set (public channel untouched)."
    exit 0
  fi
  echo "Promote-only/draft AOSPA LKM release: uploading LKM ZIP(s) to TELEGRAM_ADMIN_CHAT_ID only (public channel untouched until /promote)."
  lkm_tag="${RELEASE_TAG:-lkm-${SOURCE_BRANCH}-r${RUN_NUMBER}}"
  promote_markup="$(python3 - "${lkm_tag}" "${RUN_URL}" 2>/dev/null <<'PY' || true
import json
import re
import sys

tag, run_url = sys.argv[1].strip(), sys.argv[2].strip()
rows = []
if tag and tag != "melt-seed" and re.fullmatch(r"[A-Za-z0-9._-]+", tag) and len(f"promote:ask:{tag}".encode("utf-8")) <= 64:
    rows.append([{"text": "Promote to Public", "callback_data": f"promote:ask:{tag}"}])
if run_url.startswith("https://") and len(run_url) > 10 and " " not in run_url:
    rows.append([{"text": "Run Logs", "url": run_url}])
if rows:
    print(json.dumps({"inline_keyboard": rows}, separators=(",", ":")))
PY
)"
  mapfile -t adm_ids < <(printf '%s\n' "$TELEGRAM_ADMIN_CHAT_ID" | tr ',\t\r ' '\n' | sed '/^$/d')
  total_items="${#DELIVERY_ITEMS[@]}"
  for raw_id in "${adm_ids[@]}"; do
    parse_target "$raw_id" ""
    idx=0
    for item in "${DELIVERY_ITEMS[@]}"; do
      idx=$((idx + 1))
      IFS="$US" read -r i_mode i_var i_ver i_path <<< "$item"
      cap="$(build_public_caption "$i_mode" "$i_path" "$i_var" "$i_ver")"
      markup=""
      if (( idx == total_items )); then
        cap+=$'\n'"Release: <code>$(html_escape "${lkm_tag}")</code> (draft, admin preview)"
        markup="${promote_markup}"
      fi
      if ! is_false_flag "$SEND_ZIP" && [[ -n "$i_path" && -s "$i_path" ]]; then
        tg_send_doc "$TARGET_CHAT" "$TARGET_TOPIC" "$i_path" "$cap" "$markup"
      else
        tg_send_text "$TARGET_CHAT" "$TARGET_TOPIC" "$cap" "$markup"
      fi
    done
  done
  exit 0
fi

if [[ -n "$TELEGRAM_CHAT_ID" ]]; then
  mapfile -t pub_ids < <(printf '%s\n' "$TELEGRAM_CHAT_ID" | tr ',\t\r ' '\n' | sed '/^$/d')
  for raw_id in "${pub_ids[@]}"; do
    parse_target "$raw_id" "$TELEGRAM_TOPIC_ID"
    LAST_SENT_MSG_ID=""
    for item in "${DELIVERY_ITEMS[@]}"; do
      IFS="$US" read -r i_mode i_var i_ver i_path <<< "$item"
      cap="$(build_public_caption "$i_mode" "$i_path" "$i_var" "$i_ver")"
      if ! is_false_flag "$SEND_ZIP" && [[ -n "$i_path" && -s "$i_path" ]]; then
        tg_send_doc "$TARGET_CHAT" "$TARGET_TOPIC" "$i_path" "$cap"
      else
        tg_send_text "$TARGET_CHAT" "$TARGET_TOPIC" "$cap"
      fi
    done
    if [[ -n "$LAST_SENT_MSG_ID" ]]; then
      tg_pin_message "$TARGET_CHAT" "$LAST_SENT_MSG_ID"
    fi
  done
fi

# Optional concise completion DM to private admin chat (with GitHub run link).
if [[ -n "$TELEGRAM_ADMIN_CHAT_ID" ]] && ! is_false_flag "${TELEGRAM_ADMIN_NOTIFY_SUCCESS:-true}"; then
  variant_summary="$KSU_VARIANT"
  if (( ${#VARIANT_LABELS[@]} > 0 )); then
    variant_summary="$(IFS=', '; echo "${VARIANT_LABELS[*]}")"
  fi
  adm_ok="<b>AOSPA LKM — Build Succeeded</b>"$'\n'
  adm_ok+="Branch: $(html_escape "$SOURCE_BRANCH") | Variant: $(html_escape "$variant_summary")"$'\n'
  [[ -n "$vermagic_short" ]] && adm_ok+="Vermagic: <code>$(html_escape "$vermagic_short")</code>"$'\n'
  [[ -n "$RUN_URL" ]] && adm_ok+="Run: $(html_escape "$RUN_URL")"
  mapfile -t adm_ids < <(printf '%s\n' "$TELEGRAM_ADMIN_CHAT_ID" | tr ',\t\r ' '\n' | sed '/^$/d')
  mapfile -t pub_raw_ids < <(printf '%s\n' "$TELEGRAM_CHAT_ID" | tr ',\t\r ' '\n' | sed '/^$/d')
  for raw_id in "${adm_ids[@]}"; do
    parse_target "$raw_id" ""
    adm_chat="$TARGET_CHAT"
    adm_topic="$TARGET_TOPIC"
    dup=0
    for raw_pub in "${pub_raw_ids[@]}"; do
      parse_target "$raw_pub" "$TELEGRAM_TOPIC_ID"
      if [[ "${adm_chat,,}" == "${TARGET_CHAT,,}" && "${adm_topic}" == "${TARGET_TOPIC}" ]]; then
        dup=1
        break
      fi
    done
    if [[ "$dup" == "0" ]]; then
      tg_send_text "$adm_chat" "$adm_topic" "$adm_ok"
    fi
  done
fi
exit 0
