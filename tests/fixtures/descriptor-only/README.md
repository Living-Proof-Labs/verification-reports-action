# Descriptor-only evaluator fixtures (#94, slice 4 of #54)

- `descriptors/scenario.json`, `run.json`, `health.json`: the published descriptors,
  unmodified, at the tags `evaluators.yml` pins (`livingproof-evaluator-scenario` v1.6.0,
  `livingproof-evaluator-run` v1.9.2, `livingproof-evaluator-health` v1.3.0), read from
  each repository's `livingproof-evaluator.json`. The Health file here is the real
  published descriptor, not a stand-in.
- `stand-in-health-result.json`: a contract-shaped stand-in Health result, labelled as a
  stand-in in its display name, title, accessible name, purpose, summary and details. It
  is not a recorded Health document. The tests use it because no recorded Health result
  exists for the G1 replay and the published Health package is not run offline. Replace
  it with a recorded result when one exists (issue #99).
- `example_trial_count/`: a small test evaluator. It is not a published repository. It
  has a descriptor and a module that reads an evidence manifest and writes a contract
  result. The tests add it by changing an evaluator list only.

The tests install nothing from the network: the loader's fetch, tag resolution and
install steps are replaced, and the evaluator command runs the module in this directory.
