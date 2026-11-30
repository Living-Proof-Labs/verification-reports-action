# Advisory-only run report (capability-report#176, #191; livingproof-evaluator#98)

`report.json` is the site-bound report from the `health-consumer-report` artifact of
livingproof-evaluator-health PR #26's Actions run 46228876543 (artifact 15296693156,
29 Nov 2026), unmodified. Its only declared evaluator is advisory: its one trial,
`stock-seed-01`, has no `evaluator_results`, and the advisory result and its provenance
live in `source_bundle.assessment.advisory_results` and `advisory_provenance`.
`health.json` is the details file that result cites, from the same artifact, unmodified.

`tests/test_advisory_only_site.py` renders it with the pinned reporter and builds it
through `src/site_action.py`. Reporter v3.27.0 refuses it as a placeholder evaluator;
v3.27.7 (capability-report#191) publishes it with the advisory card alone.
