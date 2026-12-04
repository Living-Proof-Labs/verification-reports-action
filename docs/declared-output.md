# Completed declared-evaluation output (source review)

This route prepares collection for capability-verifier PR #345. It is **not
activated in the released reusable workflow**. `INPUT_DECLARED_OUTPUT=true` on
the existing `src/evaluators_run.py` entry consumes completed public Verifier
output instead of installing or running selected evaluator kinds a second time.
It does not compute grades, import private Verifier helpers, or attach named
evaluator results. The existing route remains for the currently released pins.

The upstream authenticated plan/download gates must establish the workflow,
source and image. Collection additionally binds the producer commit/version,
exact input manifest, declaration outcomes, judgments, bundle evidence and cited
JSON exports. Missing/refused/failed output exits 2, sets `failed=true`, and does
not replace an existing report. A completed FAIL is rendered as FAIL; successful
rendering does not convert it to PASS. No declared grading verdict means no grade.

## Local boundary proof

At Verifier `55ca6c2856d45c9428d3e03f5523d6f4083c8f38`, a clean wheel was installed
outside its checkout without PYTHONPATH or dependency overrides. Its existing
`tests/declared_fixture.py` test transport ran the public installed `run` once
per case over the same retained G1 input (`lpv-run-43402628666`). The synthetic
grader tests orchestration, not robot performance. No recording was generated.
Input manifest SHA-256:
`dcc6bcfe030e6ffd26c1f83b9e244a4a7c2f7a56a711734102fa98657d7c58d6`.

Completed output was arranged in the ordinary downloaded artifact layout and
passed through the actual `src/evaluators_run.py` subprocess. Rendering used the
released Reporter 4.0.11 container index
`sha256:f37f27c45860b77f3e78a68c1a6f8089449fdddf2c1ddc91744dd2447886c93f`.
No declarations, PASS and FAIL produced respectively no grade, PASS and FAIL.
Missing result, refusal, execution error and dependency failure produced no
completed output and collection exited 2 without replacing the prior report.
The report's source bundle and original evidence bytes were unchanged.

Reproduce transport/refusal regressions with `task setup` then `task verify`.
`tests/test_declared_output.py` uses compact synthetic transport documents, no
robot mock or downloaded recording. An installed candidate integration run must
supply its genuine completed `judgments.json`, `evaluators/`, `bundle/` and any
cited `reports/` alongside its original evidence artifact, then invoke:

```sh
INPUT_DECLARED_OUTPUT=true INPUT_PLAN_PATH=/path/to/plan.json \
  INPUT_DOWNLOAD_ROOT=/path/to/downloaded \
  python src/evaluators_run.py
```

## Remaining activation gate

The local development plan is not a publishable release plan. No release tag or
Verifier image digest has been invented. Hosted end-to-end proof requires an
immutable Verifier release containing the public output contract and its actual
image. Update reusable workflow refs, source checkout, API/source checks and
image pins together through review. Collection must also run for an empty
declaration list, and the superseded private-helper/filtering path must be removed
at activation. Existing production authenticity gates remain unchanged here.
No production repin, workflow dispatch, Pages publication, or historical migration
is part of this source-review change. Real Scenario threshold provenance and the
team's mock/integration lane remain separate dependencies.
