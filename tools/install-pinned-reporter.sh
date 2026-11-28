#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Install the hash-locked Reporter from site/requirements.txt and put it on PATH.
set -euo pipefail
req="${1:?usage: install-pinned-reporter.sh path/to/site/requirements.txt}"
runtime="$(mktemp -d "${RUNNER_TEMP:-/tmp}/pinned-reporter.XXXXXX")"
python3 -m venv "$runtime"
"$runtime/bin/python" -m pip install --require-hashes -r "$req"
"$runtime/bin/python" -m pip check
"$runtime/bin/livingproof-capability-report" --version
if [[ -n "${GITHUB_PATH:-}" ]]; then
  echo "$runtime/bin" >> "$GITHUB_PATH"
fi
