#!/usr/bin/env bash
# Commit staged changes to a bot branch, push it, and create or update a GitHub Pull Request
# with a graceful fallback when GitHub Actions lacks permission to open Pull Requests.
set -euo pipefail

branch=""
base="${GITHUB_REF_NAME:-main}"
title=""
body_file=""
commit_message=""
force_with_lease=false
files=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --branch)
      branch="$2"
      shift 2
      ;;
    --base)
      base="$2"
      shift 2
      ;;
    --title)
      title="$2"
      shift 2
      ;;
    --body-file)
      body_file="$2"
      shift 2
      ;;
    --commit-message)
      commit_message="$2"
      shift 2
      ;;
    --file)
      files+=("$2")
      shift 2
      ;;
    --force-with-lease)
      force_with_lease=true
      shift
      ;;
    *)
      echo "::error::Unknown option for create_auto_pr.sh: $1" >&2
      exit 1
      ;;
  esac
done

[[ -n "${branch}" && -n "${title}" && -n "${body_file}" && "${#files[@]}" -gt 0 ]] || {
  echo "::error::create_auto_pr.sh requires --branch, --title, --body-file, and at least one --file" >&2
  exit 1
}
[[ -n "${commit_message}" ]] || commit_message="${title}"

if [[ -z "$(git status --porcelain -- "${files[@]}")" ]]; then
  echo "No effective diff in ${files[*]}; skipping PR."
  exit 0
fi

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git checkout -B "${branch}"
git add -- "${files[@]}"
git commit -m "${commit_message}"

if [[ "${force_with_lease}" == "true" ]]; then
  # actions/checkout uses a single-branch refspec for main, so plain --force-with-lease
  # cannot map other branches via remote.origin.fetch and fails with `stale info`.
  # Pass the exact remote SHA (or empty string if new) explicitly to --force-with-lease.
  remote_sha="$(git ls-remote --heads origin "refs/heads/${branch}" 2>/dev/null | awk '{print $1; exit}')"
  git push "--force-with-lease=refs/heads/${branch}:${remote_sha}" origin "${branch}"
else
  git push -f origin "${branch}"
fi

existing_pr="$(gh pr list --head "${branch}" --state open --json number --jq '.[0].number // empty')"
if [[ -n "${existing_pr}" ]]; then
  gh pr edit "${existing_pr}" \
    --title "${title}" \
    --body-file "${body_file}"
  echo "Updated existing PR #${existing_pr}"
  exit 0
fi

pr_err=""
if ! pr_err="$(gh pr create \
  --base "${base}" \
  --head "${branch}" \
  --title "${title}" \
  --body-file "${body_file}" 2>&1)"; then
  if grep -qi "not permitted to create or approve pull requests" <<< "${pr_err}"; then
    pr_url="${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/pull/new/${branch}"
    echo "::warning::Branch '${branch}' was pushed, but GitHub Actions is not permitted to open PRs. Open it manually: ${pr_url}"
    if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
      {
        echo ""
        echo "> [!WARNING]"
        echo "> Branch \`${branch}\` passed validation and was pushed, but GitHub Actions cannot create Pull Requests in this repository yet."
        echo "> - **Open PR manually (1 click):** ${pr_url}"
        echo "> - **Enable Auto-PR:** *Settings → Actions → General → Workflow permissions → Allow GitHub Actions to create and approve pull requests*."
        echo ""
      } >> "${GITHUB_STEP_SUMMARY}"
    fi
  else
    echo "${pr_err}" >&2
    exit 1
  fi
else
  echo "${pr_err}"
fi
