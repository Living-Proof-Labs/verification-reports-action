# Descriptor-only evaluator fixtures (#94, slice 4 of #54)

- `descriptors/scenario.json`, `run.json`, `health.json`: the published descriptors,
  unmodified, at the tags `evaluators.yml` pins (`livingproof-evaluator-scenario` v1.6.0,
  `livingproof-evaluator-run` v1.9.2, `livingproof-evaluator-health` v1.3.0), read from
  each repository's `livingproof-evaluator.json`.
- `example_trial_count/`: a small test evaluator. It is not a published repository. It
  has a descriptor and a module that reads an evidence manifest and writes a contract
  result. The tests add it by changing an evaluator list only.

The tests install nothing from the network: the loader's fetch, tag resolution and
install steps are replaced, and the evaluator command runs the module in this directory.
