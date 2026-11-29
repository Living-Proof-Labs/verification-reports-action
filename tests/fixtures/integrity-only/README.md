# Integrity-only run report (va#110, capability-report#177)

`report.json` is the site-bound report from livingproof-evaluator-run#92's
Reports Action smoke (Actions run 46229428727, 29 Nov 2026), unmodified. It is the
same file capability-report keeps as `tests/fixtures/evaluator-run-92-smoke/report.json`
at v3.27.0. The run declares only Run Integrity: its one trial, `stock-seed-01`, has no
`evaluator_results`, and the result lives in `source_bundle.assessment.integrity_results`.

`tests/test_integrity_only_site.py` renders it with the pinned reporter and builds it
through `src/site_action.py`. Reporter v3.26.0 refuses it as a placeholder evaluator.
