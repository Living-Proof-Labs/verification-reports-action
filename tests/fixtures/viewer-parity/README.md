# Viewer parity for #86

#74 added trusted Health viewers to the reports section inside the action's own renderer.
#86 moves rendering to the reporter's `site` command and keeps the #74 hooks in the action:
validate the restored history, run `site` (listing each validated viewer run with
`--validated-viewer-run`), then compose viewers on the added runs and again on any run whose
page evidence expiry rewrote.

`tools/viewer_parity.py` drives `src/site_action.py` three times into one `published/` tree:

| Publication | Run | Created | `plain` | `viewer` | `viewer-history-only` |
|---|---|---|---|---|---|
| 1 | 1001 | 2026-11-28 | no viewer inputs | trusted-viewers | trusted-viewers |
| 2 | 1002 | 2026-11-29 | no viewer inputs | trusted-viewers + historical-viewers | same |
| 3 | 1003 | 2027-02-01 | no viewer inputs | trusted-viewers + historical-viewers | historical-viewers only |

The third publication expires the first two runs' evidence (retention 7 days).

- `run/`: the real G1 run folder from Verify run 46122371783 (artifact
  `g1-verification-report` 15254318050), with its Health v1.2.0 advisory and `health.json`.
- `livingproof-health-viewer.html`: the Health v1.4.0 release asset, SHA-256
  `9c08b355…0995`, as pinned in `config/viewers/evaluators.json`.
- `before/`: main `d135c2d` (its own renderer and #74 hooks, reporter v3.19.0).
  `viewer.SHA256SUMS` and `viewer-history-only.SHA256SUMS` were regenerated with reporter
  v3.27.7. Its only change to these trees is capability-report#183 (`ee760d2`), which adds a
  script after each trusted viewer frame to size it to its content. That changes each composed
  run's `index.html` and its `SHA256SUMS`. `plain.SHA256SUMS` is still main `d135c2d`'s list.

`tests/test_viewer_parity.py` rebuilds all three cases with this branch and compares them to
`before/` byte for byte. To repeat on another tree:

    python3 tools/viewer_parity.py OUT --run tests/fixtures/viewer-parity/run \
        --viewer tests/fixtures/viewer-parity/livingproof-health-viewer.html
