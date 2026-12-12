#!/usr/bin/env bash
# Promote a draft or beta/prerelease GitHub Release to stable and upload its verified
# flashable ZIP to the public Telegram channel (minimalist English, zero emojis, zero GitHub links).
set -euo pipefail

TAG="${1:-${PROMOTE_TAG:-}}"
SEND_PUBLIC="${SEND_PUBLIC:-true}"
TELEGRAM_AUTO_PIN="${TELEGRAM_AUTO_PIN:-true}"
DRY_RUN="${DRY_RUN:-false}"

if [[ ! "${TAG}" =~ ^[A-Za-z0-9._-]+$ ]]; then
  echo "::error::Invalid release tag '${TAG}'" >&2
  exit 1
fi
if [[ "${TAG}" == "melt-seed" ]]; then
  echo "::error::Refusing to promote internal seed tag 'melt-seed'" >&2
  exit 1
fi

work_dir="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/promote-rel.XXXXXX")"
trap 'rm -rf "${work_dir}"' EXIT

meta_json="${work_dir}/release.json"
gh release view "${TAG}" --json tagName,name,isDraft,isPrerelease,body,assets > "${meta_json}"

parsed_env="${work_dir}/parsed.env"
python3 - "${meta_json}" "${parsed_env}" <<'PY'
import json
import re
import shlex
import sys
from pathlib import Path

meta = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
body = str(meta.get("body") or "")
name = str(meta.get("name") or meta.get("tagName") or "")
is_draft = bool(meta.get("isDraft"))
is_pre = bool(meta.get("isPrerelease"))
assets = meta.get("assets") or []

zips = sorted(
    str(a.get("name") or "")
    for a in assets
    if isinstance(a, dict)
    and str(a.get("name") or "").endswith(".zip")
    and not str(a.get("name") or "").startswith("restore-boot-")
)
if not zips:
    raise SystemExit("No flashable .zip asset found on release")

zip_name = zips[0]
sha_asset = f"{zip_name}.sha256" if any(isinstance(a, dict) and a.get("name") == f"{zip_name}.sha256" for a in assets) else ""

m_uname = re.search(r"\*?\*?Kernel\s+`uname`\*?\*?\s*\|\s*`([^`]+)`", body, re.I)
uname = m_uname.group(1).strip() if m_uname else ""
if uname.lower() == "n/a":
    uname = ""

out = {
    "REL_NAME": name,
    "REL_DRAFT": "true" if is_draft else "false",
    "REL_PRERELEASE": "true" if is_pre else "false",
    "ZIP_NAME": zip_name,
    "SHA_ASSET": sha_asset,
    "UNAME_VAL": uname,
}
Path(sys.argv[2]).write_text("\n".join(f"{k}={shlex.quote(v)}" for k, v in out.items()) + "\n", encoding="utf-8")
PY

REL_NAME=""
REL_DRAFT="false"
REL_PRERELEASE="false"
ZIP_NAME=""
SHA_ASSET=""
UNAME_VAL=""
# shellcheck disable=SC1090
source "${parsed_env}"

echo "Release: ${TAG} (${REL_NAME}) | draft=${REL_DRAFT} prerelease=${REL_PRERELEASE} | asset=${ZIP_NAME}"

gh release download "${TAG}" --dir "${work_dir}" --pattern "${ZIP_NAME}"
if [[ -n "${SHA_ASSET}" ]]; then
  gh release download "${TAG}" --dir "${work_dir}" --pattern "${SHA_ASSET}"
  expected_sha="$(awk '{print $1; exit}' "${work_dir}/${SHA_ASSET}")"
  actual_sha="$(sha256sum "${work_dir}/${ZIP_NAME}" | awk '{print $1}')"
  if [[ -n "${expected_sha}" && "${actual_sha,,}" != "${expected_sha,,}" ]]; then
    echo "::error::SHA-256 mismatch for ${ZIP_NAME}: expected ${expected_sha}, got ${actual_sha}" >&2
    exit 1
  fi
else
  actual_sha="$(sha256sum "${work_dir}/${ZIP_NAME}" | awk '{print $1}')"
fi

html_escape() {
  local s="$1"
  s="${s//&/\&amp;}"
  s="${s//</\&lt;}"
  s="${s//>/\&gt;}"
  printf '%s' "${s}"
}

caption="<b>$(html_escape "${REL_NAME}")</b>"
if [[ -n "${UNAME_VAL}" ]]; then
  caption+=$'\n'"uname: <code>$(html_escape "${UNAME_VAL}")</code>"
fi
caption+=$'\n'"sha256: <code>${actual_sha}</code>"

if [[ "${DRY_RUN}" == "true" ]]; then
  echo "Dry-run enabled; would promote ${TAG} and publish ${ZIP_NAME} (${actual_sha})"
  printf '%s\n' "${caption}"
  exit 0
fi

if [[ "${REL_DRAFT}" == "true" || "${REL_PRERELEASE}" == "true" ]]; then
  gh release edit "${TAG}" --draft=false --prerelease=false
  echo "Promoted GitHub release ${TAG} to stable."
fi

if [[ "${SEND_PUBLIC}" == "true" && -n "${TELEGRAM_BOT_TOKEN:-}" && -n "${TELEGRAM_CHAT_ID:-}" ]]; then
  target_chat="$(printf '%s' "${TELEGRAM_CHAT_ID}" | tr ',\t\r ' '\n' | sed '/^$/d' | head -n1)"
  chat_id="${target_chat}"
  topic_id="${TELEGRAM_TOPIC_ID:-}"
  if [[ "${target_chat}" =~ ^([^:]+):([0-9]+)$ ]]; then
    chat_id="${BASH_REMATCH[1]}"
    topic_id="${BASH_REMATCH[2]}"
  fi
  resp_file="${work_dir}/tg-resp.json"
  topic_args=()
  if [[ -n "${topic_id}" && "${topic_id}" =~ ^[0-9]+$ ]]; then
    topic_args=(--form-string "message_thread_id=${topic_id}")
  fi
  curl -fsS --http1.1 -H 'Expect:' --connect-timeout 20 --max-time 420 \
    --config - \
    --form-string "chat_id=${chat_id}" \
    --form-string "parse_mode=HTML" \
    --form-string "caption=${caption}" \
    "${topic_args[@]}" \
    -F "document=@\"${work_dir}/${ZIP_NAME}\"" \
    -o "${resp_file}" \
    <<< "url = \"https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendDocument\""
  echo "Uploaded ${ZIP_NAME} to public Telegram channel."

  if [[ "${TELEGRAM_AUTO_PIN,,}" != "false" && "${TELEGRAM_AUTO_PIN}" != "0" ]]; then
    mid="$(python3 -c 'import json,sys; d=json.loads(open(sys.argv[1]).read()); print((d.get("result") or {}).get("message_id",""))' "${resp_file}" 2>/dev/null || true)"
    if [[ -n "${mid}" ]]; then
      curl -fsS --max-time 15 --config - \
        --data-urlencode "chat_id=${chat_id}" \
        --data-urlencode "message_id=${mid}" \
        --data-urlencode "disable_notification=true" \
        -o /dev/null \
        <<< "url = \"https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/pinChatMessage\"" || true
    fi
  fi
fi

if [[ -n "${TELEGRAM_BOT_TOKEN:-}" && -n "${TELEGRAM_ADMIN_CHAT_ID:-}" ]]; then
  adm_chat="$(printf '%s' "${TELEGRAM_ADMIN_CHAT_ID}" | tr ',\t\r ' '\n' | sed '/^$/d' | head -n1)"
  adm_chat="${adm_chat%%:*}"
  adm_msg="Promoted release ${TAG} to stable (${ZIP_NAME})"
  curl -fsS --max-time 15 --config - \
    --data-urlencode "chat_id=${adm_chat}" \
    --data-urlencode "text=${adm_msg}" \
    --data-urlencode "disable_web_page_preview=true" \
    -o /dev/null \
    <<< "url = \"https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage\"" || true
fi
exit 0
