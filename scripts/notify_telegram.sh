#!/usr/bin/env bash
# Send a Telegram message about a finished build job. A successful build also sends its zip.
# Does nothing when the bot secrets are not set, and never fails the job.
set -uo pipefail

if [[ -z "${TELEGRAM_BOT_TOKEN:-}" || -z "${TELEGRAM_CHAT_ID:-}" ]]; then
  echo "Telegram notification skipped: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not set"
  exit 0
fi

case "${JOB_STATUS:-unknown}" in
  success) icon="✅"; word="Build succeeded" ;;
  cancelled) icon="⚠️"; word="Build cancelled" ;;
  *) icon="❌"; word="Build failed" ;;
esac

release="${RELEASE_DIR:-release}"
uname_line="$(head -n1 "${release}/kernel-release.txt" 2>/dev/null || true)"
zip_path="$(find "${release}" -maxdepth 1 -name '*.zip' -print 2>/dev/null | head -n1)"
zip_name="${zip_path##*/}"
# The Bot API accepts uploads up to 50 MB. Stay a little below it.
max_zip_bytes="${MAX_ZIP_BYTES:-51380224}"

text="${icon} ${word}: ${DEVICE:-?} / ${SOURCE:-?} / ${MANAGER:-?} (r${RUN_NUMBER:-?})"
[[ -n "${uname_line}" ]] && text+=$'\n'"uname: ${uname_line}"
[[ -n "${zip_name}" ]] && text+=$'\n'"zip: ${zip_name}"
# A successful build needs no run link; a failed or cancelled one keeps it for the logs.
if [[ "${JOB_STATUS:-unknown}" != "success" ]]; then
  [[ -n "${RUN_URL:-}" ]] && text+=$'\n'"${RUN_URL}"
fi

# On success, add the app download page of each selected manager.
if [[ "${JOB_STATUS:-unknown}" == "success" ]]; then
  root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  app_lines="$(python3 - "${MANAGERS_JSON:-${root}/config/managers.json}" "${MANAGER:-}" "${release}/manager-commit.txt" 2>/dev/null <<'PY' || true
import json
import os
import subprocess
import sys
import tempfile

try:
    managers = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(0)
# manager-commit.txt holds one commit, or key=commit pairs separated by commas for several managers.
try:
    raw = open(sys.argv[3]).read().strip()
except OSError:
    raw = ""
commits = {}
for part in raw.split(","):
    key, _, value = part.partition("=")
    if value:
        commits[key.strip()] = value.strip()
names = [n.strip() for n in sys.argv[2].split(",") if n.strip()]


def commit_count(repo, sha):
    """Commits up to sha, from a bare clone without file contents. None when anything goes wrong."""
    base = os.environ.get("MANAGER_GIT_BASE", "https://github.com")
    try:
        with tempfile.TemporaryDirectory() as work:
            quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            subprocess.run(["git", "clone", "--quiet", "--bare", "--filter=blob:none", f"{base}/{repo}.git", work],
                           check=True, timeout=120, **quiet)
            out = subprocess.run(["git", "-C", work, "rev-list", "--count", sha], check=True, timeout=30,
                                 capture_output=True, text=True).stdout.strip()
            return int(out)
    except Exception:
        return None


if raw and "=" not in raw and len(names) == 1:
    commits[names[0]] = raw
for name in names:
    name = name.strip()
    key = next((k for k, v in managers.items() if k == name or name in v.get("aliases", [])), None)
    if not key or key == "none":
        continue
    entry = managers[key]
    url = entry.get("apk") or (f"https://github.com/{entry['repo']}/releases" if entry.get("repo") else "")
    commit = commits.get(name) or commits.get(key) or ""
    is_sha = len(commit) >= 8 and all(c in "0123456789abcdef" for c in commit)
    # Manager APK names carry the short commit as g<8 hex>. A manager with version_code_base also shows the
    # versionCode of its APK (base + commit count), which is the number in the file name; g<8 hex> is the fallback.
    tag = f" (g{commit[:8]})" if is_sha else ""
    base = entry.get("version_code_base")
    if is_sha and isinstance(base, int) and entry.get("repo"):
        count = commit_count(entry["repo"], commit)
        if count is not None:
            tag = f" ({base + count})"
    if url:
        print(f"{entry.get('display', key)} app: {url}{tag}")
PY
)"
  [[ -n "${app_lines}" ]] && text+=$'\n'"${app_lines}"

  # SUSFS and NoMount as recorded by the build. A missing or empty file adds nothing.
  susfs_version="$(sed -n 's/.*"\([^"]*\)".*/\1/p' "${release}/susfs-version.txt" 2>/dev/null | head -n 1 || true)"
  susfs_commit="$(tr -d '[:space:]' < "${release}/susfs-commit.txt" 2>/dev/null || true)"
  if [[ -n "${susfs_version}" || -n "${susfs_commit}" ]]; then
    susfs_line="SUSFS: ${susfs_version:-unknown}"
    [[ ${#susfs_commit} -ge 8 ]] && susfs_line+=" (${susfs_commit:0:8})"
    text+=$'\n'"${susfs_line}"
  fi
  nomount_ref=""
  nomount_sha=""
  if [[ -r "${release}/nomount-version.txt" ]]; then
    read -r nomount_ref nomount_sha < "${release}/nomount-version.txt" || true
  fi
  if [[ -n "${nomount_ref}" ]]; then
    nomount_line="NoMount: ${nomount_ref}"
    [[ ${#nomount_sha} -ge 8 ]] && nomount_line+=" (${nomount_sha:0:8})"
    text+=$'\n'"${nomount_line}"
  fi
fi

# The token goes through curl's config on stdin so it never appears in the process list.
api() {
  printf 'url = "https://api.telegram.org/bot%s/%s"\n' "${TELEGRAM_BOT_TOKEN}" "$1"
}

send_message() {
  curl -fsS --max-time 20 --config - \
    --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" \
    --data-urlencode "text=${text}" \
    --data-urlencode "disable_web_page_preview=true" \
    <<< "$(api sendMessage)" > /dev/null
}

send_document() {
  local caption="${text}" sum=""
  if [[ -f "${zip_path}.sha256" ]]; then
    sum="$(awk '{print $1; exit}' "${zip_path}.sha256")"
    [[ -n "${sum}" ]] && caption+=$'\n'"sha256: ${sum}"
  fi
  # --form-string keeps a caption that starts with @ or < from being read as a file or a value.
  # HTTP/1.1 and no Expect header avoid stalled large uploads. A stalled transfer is dropped after
  # 90 seconds below 10 KB/s instead of waiting for the full time limit. The stats line holds no secret.
  curl -fsS --http1.1 -H 'Expect:' --connect-timeout 20 --max-time 420 \
    --speed-limit 10240 --speed-time 90 --config - \
    --form-string "chat_id=${TELEGRAM_CHAT_ID}" \
    --form-string "caption=${caption:0:1000}" \
    -F "document=@${zip_path}" \
    -o /dev/null \
    --write-out 'Telegram upload: http=%{http_code} sent=%{size_upload}B speed=%{speed_upload}B/s time=%{time_total}s\n' \
    <<< "$(api sendDocument)"
}

if [[ "${JOB_STATUS:-unknown}" == "success" && "${SEND_ZIP:-true}" != "false" && -s "${zip_path}" ]]; then
  size="$(stat -c%s "${zip_path}")"
  if (( size <= max_zip_bytes )); then
    if send_document; then
      echo "Telegram notification sent with ${zip_name}"
      exit 0
    fi
    echo "::warning::Telegram zip upload failed; sending the text message instead"
  else
    text+=$'\n'"The zip is $(( size / 1048576 )) MB, too large for Telegram. Download it from the run page."
  fi
fi

if send_message; then
  echo "Telegram notification sent"
else
  echo "::warning::Telegram notification failed"
fi
exit 0
