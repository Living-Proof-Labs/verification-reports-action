# Ungraded fixture (#152)

`expected/fixture-ungraded/stock/bundle.json` is a hand-written capability bundle 1.1.0. It is the
`fixture-hallway` bundle with every grade field, every per-trial decision and the run's
decisions removed (`decisions: []`), plus one plainly fake advisory mock result
(`example-advisory`). Nobody grades the run. `expected.json` has no grade.

`tests/fixture-ungraded.test.mjs` runs it through `runAction` with the pinned reporter, which
renders it at run time. The reporter accepts an ungraded bundle from
livingproof-capability-report v4.0.11 (capability-report PR 259 and PR 262).
