# shellcheck shell=bash
# Shared Telegram Bot API helpers sourced by notify_telegram.sh,
# notify_lkm_telegram.sh, and promote_release.sh.

tg_trim_ws() {
  local s="${1:-}"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "${s}"
}

tg_is_false_flag() {
  local v
  v="$(tg_trim_ws "${1:-}")"
  v="${v,,}"
  [[ "${v}" == "false" || "${v}" == "0" || "${v}" == "no" ]]
}

tg_is_true_flag() {
  local v
  v="$(tg_trim_ws "${1:-}")"
  v="${v,,}"
  [[ "${v}" == "true" || "${v}" == "1" || "${v}" == "yes" ]]
}

tg_html_escape() {
  local s="${1:-}"
  s="${s//&/\&amp;}"
  s="${s//</\&lt;}"
  s="${s//>/\&gt;}"
  printf '%s' "${s}"
}

tg_single_line() {
  local s="${1:-}"
  s="${s//$'\r'/ }"
  s="${s//$'\n'/ }"
  printf '%s' "${s}"
}

# Token goes via curl --config stdin so it never appears in process args.
tg_api_config() {
  printf 'url = "https://api.telegram.org/bot%s/%s"\n' "${TELEGRAM_BOT_TOKEN:-}" "$1"
}

tg_split_targets() {
  printf '%s\n' "${1:-}" | tr ',\t\r ' '\n' | sed '/^$/d'
}

TG_TARGET_CHAT=""
TG_TARGET_TOPIC=""
TARGET_CHAT=""
TARGET_TOPIC=""

tg_parse_target() {
  local raw="${1:-}" default_topic="${2:-}"
  TG_TARGET_CHAT="${raw}"
  TG_TARGET_TOPIC="${default_topic}"
  if [[ "${raw}" =~ ^([^:]+):([0-9]+)$ ]]; then
    TG_TARGET_CHAT="${BASH_REMATCH[1]}"
    TG_TARGET_TOPIC="${BASH_REMATCH[2]}"
  fi
  if [[ -n "${TG_TARGET_TOPIC}" && ! "${TG_TARGET_TOPIC}" =~ ^[0-9]+$ ]]; then
    TG_TARGET_TOPIC=""
  fi
  TARGET_CHAT="${TG_TARGET_CHAT}"
  TARGET_TOPIC="${TG_TARGET_TOPIC}"
}

# Resolve per-source forum topic ID from TELEGRAM_TOPIC_MAP
# (comma, tab, or newline separated "source=topic_id" pairs).
tg_resolve_topic_from_map() {
  local map_raw="${1:-}" src_raw="${2:-}"
  map_raw="${map_raw//$'\r'/}"
  map_raw="${map_raw//$'\n'/,}"
  map_raw="${map_raw//$'\t'/,}"
  [[ -n "${map_raw}" && -n "${src_raw}" ]] || return 0
  local src_lc pair key val cand
  src_lc="$(tg_trim_ws "${src_raw}")"
  src_lc="${src_lc,,}"
  local -a candidates=("${src_lc}")
  case "${src_lc}" in
    aospa-shadedark) candidates+=("aospa") ;;
    aospa) candidates+=("aospa-shadedark") ;;
    aospa-lkm) candidates+=("lkm" "aospa") ;;
  esac
  local -a pairs=()
  IFS=',' read -r -a pairs <<< "${map_raw}"
  for cand in "${candidates[@]}"; do
    for pair in "${pairs[@]}"; do
      [[ "${pair}" == *=* ]] || continue
      key="$(tg_trim_ws "${pair%%=*}")"
      val="$(tg_trim_ws "${pair#*=}")"
      if [[ "${key,,}" == "${cand}" && "${val}" =~ ^[0-9]+$ ]]; then
        printf '%s\n' "${val}"
        return 0
      fi
    done
  done
}

tg_extract_message_id() {
  local file="${1:-}"
  [[ -n "${file}" && -s "${file}" ]] || return 0
  python3 - "${file}" 2>/dev/null <<'PY' || true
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

tg_pin_chat_message() {
  local chat_id="${1:-}" msg_id="${2:-}"
  [[ -n "${chat_id}" && -n "${msg_id}" && "${msg_id}" =~ ^[0-9]+$ ]] || return 0
  if curl -fsS --max-time 15 --config - \
    --data-urlencode "chat_id=${chat_id}" \
    --data-urlencode "message_id=${msg_id}" \
    --data-urlencode "disable_notification=true" \
    <<< "$(tg_api_config pinChatMessage)" > /dev/null; then
    echo "Telegram message pinned (${msg_id})"
  else
    echo "::warning::Telegram auto-pin failed (ensure bot has 'Pin Messages' permission)"
  fi
}

# Short compatibility aliases for scripts sourcing this library directly.
trim_ws() { tg_trim_ws "$@"; }
is_false_flag() { tg_is_false_flag "$@"; }
is_true_flag() { tg_is_true_flag "$@"; }
html_escape() { tg_html_escape "$@"; }
single_line() { tg_single_line "$@"; }
api() { tg_api_config "$@"; }
parse_target() { tg_parse_target "$@"; }
