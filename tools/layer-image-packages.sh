#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Layer the livingproof image's packages under this checkout's dev environment (#168).
# The Reporter and Common come from the image's /opt/livingproof, not from a pin in
# pyproject.toml, so the tests run against the Reporter the Action runs.
#
# A venv made with `--system-site-packages` over /opt/livingproof does not see it:
# /opt/livingproof is itself a venv, and the flag reaches only its base interpreter's
# packages. A .pth file in the dev environment names the image's site-packages instead.
set -euo pipefail

image="${LIVINGPROOF_IMAGE_VENV:-/opt/livingproof}"
dev="${UV_PROJECT_ENVIRONMENT:-.venv}"

if [[ ! -x "$image/bin/livingproof-capability-report" ]]; then
  echo "$image has no livingproof-capability-report. Run in the livingproof image" >&2
  echo "(ghcr.io/living-proof-labs/livingproof, development tag) or set LIVINGPROOF_IMAGE_VENV." >&2
  exit 1
fi
if [[ ! -x "$dev/bin/python" ]]; then
  echo "$dev is not a Python environment. Run uv sync first." >&2
  exit 1
fi

probe() { "$1/bin/python" -c "$2"; }
purelib='import sysconfig; print(sysconfig.get_paths()["purelib"])'
minor='import sys; print("%d.%d" % sys.version_info[:2])'
if [[ "$(probe "$image" "$minor")" != "$(probe "$dev" "$minor")" ]]; then
  echo "$dev runs Python $(probe "$dev" "$minor"), the image's venv runs $(probe "$image" "$minor")." >&2
  exit 1
fi

probe "$image" "$purelib" > "$(probe "$dev" "$purelib")/livingproof-image.pth"
# Tests and src/report.mjs look for the Reporter command in the checkout's environment.
ln -sf "$image/bin/livingproof-capability-report" "$dev/bin/livingproof-capability-report"

# Fail here, not in a test, when the layering does not reach the image's modules.
probe "$dev" '
import importlib.metadata as m, livingproof_capability_report, livingproof_common  # noqa: F401
print("Reporter %s, Common %s" % (m.version("livingproof-capability-report"), m.version("livingproof-common")))
' | sed 's/^/Packages from the livingproof image: /'
"$dev/bin/livingproof-capability-report" --version | head -n 1
