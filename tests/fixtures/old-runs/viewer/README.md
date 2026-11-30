# A reports tree published with a trusted viewer (#116)

`published/` is the reports tree main `90edcce` (v4.2.0) published for
one run, `1001`, with the Health v1.4.0 viewer composed into its page. Nothing in it was
edited after publication.

It was built with the trusted-viewer path that #116 removes, from the real G1 run folder
of Verify run 46122371783 (then `tests/fixtures/viewer-parity/run/`) and the Health
v1.4.0 release asset `livingproof-health-viewer.html` (SHA-256 `9c08b355…0995`):
`tools/viewer_parity.py`'s first `viewer` publication (`run_site_action` with
`INPUT_TRUSTED_VIEWERS=config/viewers/evaluators.json` and the Health v1.2.0 evaluator
line), copied out of its `published/` directory. To rebuild it, check out `90edcce` and run
that publication.

`tests/test_no_evaluator_viewers.py` restores this tree through a Pages archive and checks
the run stays byte for byte.
