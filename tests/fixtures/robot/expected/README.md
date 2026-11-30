# Fixture bundles (hand-made)

Each `<definition>/<configuration>/bundle.json` here is a **hand-written** capability bundle
1.1.0, not output from capability-verifier or a robot run. It is kept as small as the pinned
reporter accepts (for `render` and for `site`): one trial, no evidence entries, no
assessments, one placeholder evaluator result (`fixture`, which `site` requires per
trial), and placeholder spec, producer and environment values (`fixture`, `v0.0.0`,
all-zero commits). Its grade, `k` and `n` match the `expected.json` beside it.

Fixture runs render `report.json`, `report.md`, `report.html` and `report.txt` from this
bundle with the reporter the repository pins (`livingproof-capability-report render`), at run
time. Rendered reports are not committed, so a reporter bump needs no fixture regeneration
(#131).
