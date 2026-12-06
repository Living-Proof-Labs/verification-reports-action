#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Put the livingproof image's Reporter, `livingproof-capability-report`, on PATH (#169).
# A job that already runs in the image has it. Any other job gets a shim that runs the
# image pinned in tools/image-reporter/Dockerfile, so no Reporter is installed with pip.
#
# INSTALL (the Action's `install` input) is handed to `livingproof install` unchanged and
# unparsed (#214). Empty installs nothing and the image runs exactly as pinned. The shim
# starts a new container per call, so the install is committed once into a local image
# that the shim then runs. A job already in the image installs in place. The command's
# --json output is kept as written, and its path is the step output install-json, which
# run.json records verbatim. vra#172 removes this shim.
set -euo pipefail

install_specs="${INSTALL:-}"

if command -v livingproof-capability-report >/dev/null 2>&1; then
  if [[ -n "${install_specs//[[:space:]]/}" ]]; then
    install_json="$(mktemp "${RUNNER_TEMP:-/tmp}/livingproof-install.XXXXXX")"
    set -f
    # shellcheck disable=SC2086
    livingproof install --json $install_specs > "$install_json"
    set +f
    cat "$install_json"
    if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
      echo "install-json=$install_json" >> "$GITHUB_OUTPUT"
    fi
  fi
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
if [[ -n "${install_specs//[[:space:]]/}" ]]; then
  container="vra-install-$$"
  trap 'docker rm --force "$container" >/dev/null 2>&1 || true' EXIT
  install_json="$(mktemp "${RUNNER_TEMP:-/tmp}/livingproof-install.XXXXXX")"
  set -f
  # shellcheck disable=SC2086
  docker run --name "$container" "$image" install --json $install_specs > "$install_json"
  set +f
  cat "$install_json"
  image="vra-livingproof-install:$$"
  docker commit --quiet "$container" "$image" >/dev/null
fi
if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
  echo "image=$image" >> "$GITHUB_OUTPUT"
  if [[ -n "${install_json:-}" ]]; then
    echo "install-json=$install_json" >> "$GITHUB_OUTPUT"
  fi
fi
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
