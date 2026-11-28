# Descriptor-only evaluator fixtures (#94, slice 4 of #54)

- `descriptors/scenario.json`, `run.json`, `health.json`: the published descriptors,
  unmodified, at the tags `evaluators.yml` pins (`livingproof-evaluator-scenario` v1.6.0,
  `livingproof-evaluator-run` v1.9.2, `livingproof-evaluator-health` v1.3.0), read from
  each repository's `livingproof-evaluator.json`. The Health file here is the real
  published descriptor.
- `health-real/`: the genuine result Health v1.3.0 wrote when run offline on the recorded
  G1 production run 45754832566, plus a README. The tests rebuild Health's `health.json`
  from that run's recorded details document and check it against the digest the result
  cites. This is not a stand-in.
- `example_trial_count/`: a small test evaluator. It is not a published repository. It
  has a descriptor and a module that reads an evidence manifest and writes a contract
  result. The tests add it by changing an evaluator list only.

The tests install nothing from the network: the loader's fetch, tag resolution and
install steps are replaced, and the evaluator command runs the module in this directory.
