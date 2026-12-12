#!/usr/bin/env bash
# Promote a draft or beta/prerelease GitHub Release to stable and upload its verified
# flashable ZIP(s) to the public Telegram channel (minimalist English, zero emojis, zero GitHub links).
set -euo pipefail

TAG="${1:-${PROMOTE_TAG:-}}"
SEND_PUBLIC="${SEND_PUBLIC:-true}"
TELEGRAM_AUTO_PIN="${TELEGRAM_AUTO_PIN:-true}"
DRY_RUN="${DRY_RUN:-false}"
FORCE_PROMOTE="${FORCE_PROMOTE:-false}"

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
view_ok="false"
for attempt in 1 2 3 4; do
  if gh release view "${TAG}" --json tagName,name,isDraft,isPrerelease,body,assets > "${meta_json}" 2>/dev/null; then
    view_ok="true"
    break
  fi
  if (( attempt < 4 )); then
    echo "Release ${TAG} not visible yet (attempt ${attempt}/4); waiting 5s..."
    sleep 5
  fi
done
if [[ "${view_ok}" != "true" ]]; then
  gh release view "${TAG}" --json tagName,name,isDraft,isPrerelease,body,assets > "${meta_json}"
fi

parsed_env="${work_dir}/parsed.env"
zips_list="${work_dir}/zips.txt"
python3 - "${meta_json}" "${parsed_env}" "${zips_list}" <<'PY'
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
asset_names = {str(a.get("name") or "") for a in assets if isinstance(a, dict)}

zips = sorted(
    str(a.get("name") or "")
    for a in assets
    if isinstance(a, dict)
    and str(a.get("name") or "").endswith(".zip")
    and not str(a.get("name") or "").startswith("restore-boot-")
)
if not zips:
    raise SystemExit("No flashable .zip asset found on release")

def strip_urls(val: str) -> str:
    # Remove markdown links [label](url) -> label and bare https:// URLs
    val = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", val)
    val = re.sub(r"https?://\S+", "", val)
    val = re.sub(r"\s+", " ", val).strip(" ·|-")
    return val

m_uname = re.search(r"\*?\*?Kernel\s+`uname`\*?\*?\s*\|\s*`([^`]+)`", body, re.I)
if not m_uname:
    m_uname = re.search(r"\*\*Vermagic:\*\*\s*`([^`]+)`", body, re.I)
uname = m_uname.group(1).strip() if m_uname else ""
if uname.lower() == "n/a":
    uname = ""

extra_lines: list[str] = []
for label, pat in (
    ("Manager", r"\|\s*\*?\*?(?:Root\s+manager|Manager)\*?\*?\s*\|\s*([^|\n]+)\|"),
    ("SUSFS", r"\|\s*\*?\*?SUSFS\*?\*?\s*\|\s*([^|\n]+)\|"),
    ("NoMount", r"\|\s*\*?\*?NoMount\*?\*?\s*\|\s*([^|\n]+)\|"),
    ("Droidspaces", r"\|\s*\*?\*?Droidspaces\*?\*?\s*\|\s*([^|\n]+)\|"),
    ("Extra Kconfig", r"\|\s*\*?\*?Extra\s+Kconfig\*?\*?\s*\|\s*([^|\n]+)\|"),
):
    m = re.search(pat, body, re.I)
    if m:
        val = strip_urls(m.group(1).replace("`", "").strip())
        if val and val.lower() not in {"none", "disabled", "n/a", "-", "false"}:
            extra_lines.append(f"{label}: {val}")

has_sha256sums = "SHA256SUMS.txt" in asset_names
sha_sidecars = sorted(n for n in asset_names if n.endswith(".sha256"))
Path(sys.argv[3]).write_text("\n".join(zips) + "\n", encoding="utf-8")

out = {
    "REL_NAME": name,
    "REL_DRAFT": "true" if is_draft else "false",
    "REL_PRERELEASE": "true" if is_pre else "false",
    "ZIP_NAME": zips[0],
    "HAS_SHA256SUMS": "true" if has_sha256sums else "false",
    "SHA_SIDECARS": " ".join(sha_sidecars),
    "UNAME_VAL": uname,
    "EXTRA_META": "\n".join(extra_lines),
}
Path(sys.argv[2]).write_text("\n".join(f"{k}={shlex.quote(v)}" for k, v in out.items()) + "\n", encoding="utf-8")
PY

REL_NAME=""
REL_DRAFT="false"
REL_PRERELEASE="false"
ZIP_NAME=""
HAS_SHA256SUMS="false"
SHA_SIDECARS=""
UNAME_VAL=""
EXTRA_META=""
# shellcheck disable=SC1090
source "${parsed_env}"

mapfile -t ZIPS < "${zips_list}"
echo "Release: ${TAG} (${REL_NAME}) | draft=${REL_DRAFT} prerelease=${REL_PRERELEASE} | assets=${ZIPS[*]}"

if [[ "${REL_DRAFT}" == "false" && "${REL_PRERELEASE}" == "false" && "${FORCE_PROMOTE}" != "true" && "${DRY_RUN}" != "true" ]]; then
  echo "Release ${TAG} is already published (not draft/prerelease); skipping duplicate public upload. Use force=true to re-publish."
  if [[ -n "${TELEGRAM_BOT_TOKEN:-}" && -n "${TELEGRAM_ADMIN_CHAT_ID:-}" ]]; then
    adm_chat="$(printf '%s' "${TELEGRAM_ADMIN_CHAT_ID}" | tr ',\t\r ' '\n' | sed '/^$/d' | head -n1)"
    adm_chat="${adm_chat%%:*}"
    adm_msg="Skipped promote: ${TAG} is already published (pass force to re-post)."
    curl -fsS --max-time 15 --config - \
      --data-urlencode "chat_id=${adm_chat}" \
      --data-urlencode "text=${adm_msg}" \
      --data-urlencode "disable_web_page_preview=true" \
      -o /dev/null \
      <<< "url = \"https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage\"" || true
  fi
  exit 0
fi

if [[ "${HAS_SHA256SUMS}" == "true" ]]; then
  gh release download "${TAG}" --dir "${work_dir}" --pattern "SHA256SUMS.txt" || true
fi

html_escape() {
  local s="$1"
  s="${s//&/\&amp;}"
  s="${s//</\&lt;}"
  s="${s//>/\&gt;}"
  printf '%s' "${s}"
}

declare -A ZIP_SHAS=()
for zname in "${ZIPS[@]}"; do
  gh release download "${TAG}" --dir "${work_dir}" --pattern "${zname}"
  actual_sha="$(sha256sum "${work_dir}/${zname}" | awk '{print $1}')"
  expected_sha=""
  if [[ " ${SHA_SIDECARS} " == *" ${zname}.sha256 "* ]] && gh release download "${TAG}" --dir "${work_dir}" --pattern "${zname}.sha256" 2>/dev/null; then
    expected_sha="$(awk '{print $1; exit}' "${work_dir}/${zname}.sha256")"
  elif [[ -s "${work_dir}/SHA256SUMS.txt" ]]; then
    expected_sha="$(awk -v f="${zname}" '$2 == f || $2 == "*"f {print $1; exit}' "${work_dir}/SHA256SUMS.txt")"
  fi
  if [[ -n "${expected_sha}" && "${actual_sha,,}" != "${expected_sha,,}" ]]; then
    echo "::error::SHA-256 mismatch for ${zname}: expected ${expected_sha}, got ${actual_sha}" >&2
    exit 1
  fi
  ZIP_SHAS["${zname}"]="${actual_sha}"
done

build_caption() {
  local zname="$1" sha="$2" cap=""
  cap="<b>$(html_escape "${REL_NAME}")</b>"
  if [[ -n "${UNAME_VAL}" ]]; then
    cap+=$'\n'"uname: <code>$(html_escape "${UNAME_VAL}")</code>"
  fi
  if [[ -n "${EXTRA_META}" ]]; then
    local line
    while IFS= read -r line; do
      [[ -n "${line}" ]] && cap+=$'\n'"$(html_escape "${line}")"
    done <<< "${EXTRA_META}"
  fi
  if (( ${#ZIPS[@]} > 1 )); then
    cap+=$'\n'"File: <code>$(html_escape "${zname}")</code>"
  fi
  cap+=$'\n'"sha256: <code>${sha}</code>"
  printf '%s' "${cap}"
}

if [[ "${DRY_RUN}" == "true" ]]; then
  echo "Dry-run enabled; would promote ${TAG} and publish ${ZIP_NAME} (${ZIP_SHAS[${ZIP_NAME}]})"
  build_caption "${ZIP_NAME}" "${ZIP_SHAS[${ZIP_NAME}]}"
  printf '\n'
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
  topic_args=()
  if [[ -n "${topic_id}" && "${topic_id}" =~ ^[0-9]+$ ]]; then
    topic_args=(--form-string "message_thread_id=${topic_id}")
  fi
  last_mid=""
  for zname in "${ZIPS[@]}"; do
    resp_file="${work_dir}/tg-resp.json"
    caption="$(build_caption "${zname}" "${ZIP_SHAS[${zname}]}")"
    curl -fsS --http1.1 -H 'Expect:' --connect-timeout 20 --max-time 420 \
      --config - \
      --form-string "chat_id=${chat_id}" \
      --form-string "parse_mode=HTML" \
      --form-string "caption=${caption}" \
      "${topic_args[@]}" \
      -F "document=@\"${work_dir}/${zname}\"" \
      -o "${resp_file}" \
      <<< "url = \"https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendDocument\""
    echo "Uploaded ${zname} to public Telegram channel."
    mid="$(python3 -c 'import json,sys; d=json.loads(open(sys.argv[1]).read()); print((d.get("result") or {}).get("message_id",""))' "${resp_file}" 2>/dev/null || true)"
    if [[ -n "${mid}" ]]; then
      last_mid="${mid}"
    fi
  done

  if [[ -n "${last_mid}" && "${TELEGRAM_AUTO_PIN,,}" != "false" && "${TELEGRAM_AUTO_PIN}" != "0" ]]; then
    curl -fsS --max-time 15 --config - \
      --data-urlencode "chat_id=${chat_id}" \
      --data-urlencode "message_id=${last_mid}" \
      --data-urlencode "disable_notification=true" \
      -o /dev/null \
      <<< "url = \"https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/pinChatMessage\"" || true
  fi
fi

if [[ -n "${TELEGRAM_BOT_TOKEN:-}" && -n "${TELEGRAM_ADMIN_CHAT_ID:-}" ]]; then
  adm_chat="$(printf '%s' "${TELEGRAM_ADMIN_CHAT_ID}" | tr ',\t\r ' '\n' | sed '/^$/d' | head -n1)"
  adm_chat="${adm_chat%%:*}"
  adm_msg="Promoted release ${TAG} to stable (${ZIPS[*]})"
  curl -fsS --max-time 15 --config - \
    --data-urlencode "chat_id=${adm_chat}" \
    --data-urlencode "text=${adm_msg}" \
    --data-urlencode "disable_web_page_preview=true" \
    -o /dev/null \
    <<< "url = \"https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage\"" || true
fi
exit 0
