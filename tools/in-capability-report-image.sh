#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run the reporter, or a Python script with the reporter's Python, inside the
# digest-pinned image src/capability-report-image.mjs resolved (#118).
#
#   in-capability-report-image.sh ARGS...                 the image's own entrypoint
#   in-capability-report-image.sh --python SCRIPT ARGS... python in the image
#
# The container runs as this user, in this working directory, with the paths a
# step reads and writes mounted at the same place: the working directory, this
# Action's checkout, the workspace, the runner temp directory (GITHUB_OUTPUT and
# GITHUB_ENV live there) and the temp directory. INPUT_*, GITHUB_* and RUNNER_*
# variables are passed through.
set -euo pipefail

image="${CAPABILITY_REPORT_IMAGE:-}"
if [[ -z "$image" ]]; then
  echo "CAPABILITY_REPORT_IMAGE is not set. Run src/capability-report-image.mjs first." >&2
  exit 2
fi
if [[ ! "$image" =~ ^ghcr\.io/living-proof-labs/livingproof-capability-report:[0-9]+\.[0-9]+\.[0-9]+@sha256:[0-9a-f]{64}$ ]]; then
  echo "CAPABILITY_REPORT_IMAGE must be the digest-pinned reporter image, found $image." >&2
  exit 2
fi

entrypoint=()
if [[ "${1:-}" == "--python" ]]; then
  entrypoint=(--entrypoint python)
  shift
fi

action_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
mounts=()
seen=" "
for dir in "$PWD" "$action_root" "${GITHUB_WORKSPACE:-}" "${RUNNER_TEMP:-}" "${TMPDIR:-/tmp}"; do
  [[ -n "$dir" && -d "$dir" ]] || continue
  dir="$(cd "$dir" && pwd -P)"
  [[ "$seen" == *" $dir "* ]] && continue
  seen+="$dir "
  mounts+=(-v "$dir:$dir")
done

envs=(-e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1)
while IFS= read -r name; do
  case "$name" in
    INPUT_* | GITHUB_* | RUNNER_* | SITE_ACTION_PATH | CAPABILITY_REPORT_*) envs+=(-e "$name") ;;
  esac
done < <(compgen -e)

exec docker run --rm --user "$(id -u):$(id -g)" -w "$(pwd -P)" "${mounts[@]}" "${envs[@]}" \
  "${entrypoint[@]}" "$image" "$@"
