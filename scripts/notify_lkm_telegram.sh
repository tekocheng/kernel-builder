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
JOB_STATUS="${JOB_STATUS:-unknown}"

if [[ -z "$TELEGRAM_BOT_TOKEN" ]]; then
  echo "Telegram notification skipped: TELEGRAM_BOT_TOKEN is not set"
  exit 0
fi

tg_send_text() {
  local chat_id="$1" topic_id="$2" msg="$3"
  local -a args=(
    -fsS --max-time 25 --retry 2
    -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage"
    -F "chat_id=${chat_id}"
    -F "parse_mode=HTML"
    -F "disable_web_page_preview=true"
    --form-string "text=${msg}"
  )
  [[ -n "$topic_id" ]] && args+=(-F "message_thread_id=${topic_id}")
  curl "${args[@]}" >/dev/null || echo "::warning::Telegram sendMessage failed for target"
}

tg_send_doc() {
  local chat_id="$1" topic_id="$2" file_path="$3" caption="$4"
  local -a args=(
    -fsS --max-time 120 --retry 2
    -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendDocument"
    -F "chat_id=${chat_id}"
    -F "parse_mode=HTML"
    -F "document=@${file_path}"
    --form-string "caption=${caption}"
  )
  [[ -n "$topic_id" ]] && args+=(-F "message_thread_id=${topic_id}")
  curl "${args[@]}" >/dev/null || echo "::warning::Telegram sendDocument failed for $(basename "$file_path")"
}

TARGET_CHAT=""
TARGET_TOPIC=""

parse_target() {
  local raw="$1"
  TARGET_CHAT="$raw"
  TARGET_TOPIC="$TELEGRAM_TOPIC_ID"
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
NOMOUNT_TAG="${NOMOUNT_TAG:-}"
NOMOUNT_KO_PATH="${NOMOUNT_KO_PATH:-}"
KSU_BUNDLE_ZIP="${KSU_BUNDLE_ZIP:-}"
NOMOUNT_ZIP_PATH="${NOMOUNT_ZIP_PATH:-}"
SEND_ZIP="${SEND_ZIP:-true}"
SEND_NOMOUNT_ZIP="${SEND_NOMOUNT_ZIP:-true}"
RUN_NUMBER="${RUN_NUMBER:-0}"
RUN_URL="${RUN_URL:-}"
ERROR_EXCERPT="${ERROR_EXCERPT:-}"

# Keep numeric version code only; never expose git hashes as manager version.
clean_ksu_ver=""
if [[ "$KSU_VERSION" =~ ^[0-9]+$ ]]; then
  clean_ksu_ver="$KSU_VERSION"
fi

vermagic_short=""
if [[ -n "$LKM_VERMAGIC" ]]; then
  vermagic_short="$(printf '%s' "$LKM_VERMAGIC" | awk '{print $1}')"
fi

# Non-success alerts go strictly to TELEGRAM_ADMIN_CHAT_ID (never public channel).
if [[ "$JOB_STATUS" != "success" ]]; then
  if [[ -z "$TELEGRAM_ADMIN_CHAT_ID" ]]; then
    echo "Skipping non-success Telegram alert: TELEGRAM_ADMIN_CHAT_ID is not set"
    exit 0
  fi
  status_label="Build Failed"
  [[ "$JOB_STATUS" == "cancelled" ]] && status_label="Build Cancelled"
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
    parse_target "$raw_id"
    tg_send_text "$TARGET_CHAT" "" "$admin_msg"
  done
  exit 0
fi

# Public channel caption (strictly zero emojis and zero GitHub links).
build_public_caption() {
  local mode="$1" file_path="$2" sha_short="" cap=""
  if [[ -n "$file_path" && -s "$file_path" ]]; then
    sha_short="$(sha256sum "$file_path" | awk '{print substr($1, 1, 12)}')"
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
    cap+="Branch: <code>$(html_escape "$SOURCE_BRANCH")</code> | Variant: <code>$(html_escape "$KSU_VARIANT")</code>"
    [[ -n "$clean_ksu_ver" ]] && cap+=" (<code>${clean_ksu_ver}</code>)"
    cap+=$'\n'
    [[ -n "$vermagic_short" ]] && cap+="Vermagic: <code>$(html_escape "$vermagic_short")</code>"$'\n'
    [[ -n "$sha_short" ]] && cap+="SHA-256: <code>${sha_short}</code>"$'\n'
    cap+="Install: Extract kernelsu.ko and patch init_boot.img."$'\n'
    cap+="#marble #aospa #lkm #kernelsu"
  fi
  printf '%s' "$cap"
}

if [[ -n "$TELEGRAM_CHAT_ID" ]]; then
  mapfile -t pub_ids < <(printf '%s\n' "$TELEGRAM_CHAT_ID" | tr ',\t\r ' '\n' | sed '/^$/d')
  for raw_id in "${pub_ids[@]}"; do
    parse_target "$raw_id"
    if [[ "$INCLUDE_KSU" == "true" ]]; then
      ksu_cap="$(build_public_caption "ksu" "$KSU_BUNDLE_ZIP")"
      if ! is_false_flag "$SEND_ZIP" && [[ -n "$KSU_BUNDLE_ZIP" && -s "$KSU_BUNDLE_ZIP" ]]; then
        tg_send_doc "$TARGET_CHAT" "$TARGET_TOPIC" "$KSU_BUNDLE_ZIP" "$ksu_cap"
      else
        tg_send_text "$TARGET_CHAT" "$TARGET_TOPIC" "$ksu_cap"
      fi
    fi
    if [[ "$INCLUDE_NOMOUNT" == "true" ]] && ! is_false_flag "$SEND_NOMOUNT_ZIP"; then
      nm_cap="$(build_public_caption "nomount" "$NOMOUNT_ZIP_PATH")"
      if ! is_false_flag "$SEND_ZIP" && [[ -n "$NOMOUNT_ZIP_PATH" && -s "$NOMOUNT_ZIP_PATH" ]]; then
        tg_send_doc "$TARGET_CHAT" "$TARGET_TOPIC" "$NOMOUNT_ZIP_PATH" "$nm_cap"
      else
        tg_send_text "$TARGET_CHAT" "$TARGET_TOPIC" "$nm_cap"
      fi
    fi
  done
fi

# Optional concise completion DM to private admin chat (with GitHub run link).
if [[ -n "$TELEGRAM_ADMIN_CHAT_ID" ]] && ! is_false_flag "${TELEGRAM_ADMIN_NOTIFY_SUCCESS:-true}"; then
  adm_ok="<b>AOSPA LKM — Build Succeeded</b>"$'\n'
  adm_ok+="Branch: $(html_escape "$SOURCE_BRANCH") | Variant: $(html_escape "$KSU_VARIANT")"
  [[ -n "$clean_ksu_ver" ]] && adm_ok+=" (${clean_ksu_ver})"
  adm_ok+=$'\n'
  [[ -n "$vermagic_short" ]] && adm_ok+="Vermagic: <code>$(html_escape "$vermagic_short")</code>"$'\n'
  [[ -n "$RUN_URL" ]] && adm_ok+="Run: $(html_escape "$RUN_URL")"
  mapfile -t adm_ids < <(printf '%s\n' "$TELEGRAM_ADMIN_CHAT_ID" | tr ',\t\r ' '\n' | sed '/^$/d')
  mapfile -t pub_base_ids < <(printf '%s\n' "$TELEGRAM_CHAT_ID" | tr ',\t\r ' '\n' | sed -E 's/:[0-9]+$//;/^$/d')
  for raw_id in "${adm_ids[@]}"; do
    parse_target "$raw_id"
    dup=0
    for pub_id in "${pub_base_ids[@]}"; do
      if [[ "$TARGET_CHAT" == "$pub_id" ]]; then
        dup=1
        break
      fi
    done
    if [[ "$dup" == "0" ]]; then
      tg_send_text "$TARGET_CHAT" "" "$adm_ok"
    fi
  done
fi
