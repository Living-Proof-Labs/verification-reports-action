#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Put the livingproof image's Reporter, `livingproof-capability-report`, on PATH (#169).
# A job that already runs in the image has it. Any other job gets a shim that runs the
# image pinned in tools/image-reporter/Dockerfile, so no Reporter is installed with pip.
set -euo pipefail

if command -v livingproof-capability-report >/dev/null 2>&1; then
  livingproof-capability-report --version
  exit 0
fi

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
image="$(sed -n 's/^FROM[[:space:]]\{1,\}\([^[:space:]]\{1,\}\).*/\1/p' "$here/image-reporter/Dockerfile" | head -n 1)"
if [[ -z "$image" ]]; then
  echo "tools/image-reporter/Dockerfile has no FROM line naming the livingproof image" >&2
  exit 1
fi

docker pull --quiet "$image" >/dev/null
shim_dir="$(mktemp -d "${RUNNER_TEMP:-/tmp}/image-reporter.XXXXXX")"
# Same paths inside and outside the container, so every path the caller passes resolves.
mounts=(/tmp)
for mount in "${GITHUB_WORKSPACE:-$PWD}" "${RUNNER_TEMP:-}"; do
  [[ -n "$mount" ]] && [[ " ${mounts[*]} " != *" $mount "* ]] && mounts+=("$mount")
done
{
  echo '#!/usr/bin/env bash'
  echo 'args=()'
  echo 'while IFS= read -r name; do'
  echo '  case "$name" in GITHUB_TOKEN) ;; GITHUB_*|RUNNER_*|CI|TZ|SOURCE_DATE_EPOCH|VERIFICATION_*) args+=(-e "$name") ;; esac'
  echo 'done < <(compgen -e)'
  printf 'exec docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp "${args[@]}"'
  for mount in "${mounts[@]}"; do printf ' -v %q' "$mount:$mount"; done
  printf ' -w "$PWD" --entrypoint livingproof-capability-report %q "$@"\n' "$image"
} > "$shim_dir/livingproof-capability-report"
chmod +x "$shim_dir/livingproof-capability-report"
if [[ -n "${GITHUB_PATH:-}" ]]; then
  echo "$shim_dir" >> "$GITHUB_PATH"
fi
PATH="$shim_dir:$PATH" livingproof-capability-report --version
