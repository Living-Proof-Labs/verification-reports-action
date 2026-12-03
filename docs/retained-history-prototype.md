# Retained history baseline prototype

This design is local and not enabled by any production caller. `retained-history`
requires an explicit `true`; the default is `false`. Ordinary Pages artifact
restoration and missing/expired-history refusal remain the default behavior.

Recovery produces a bounded `history-baseline.json` receipt after the site build.
It records the actual successful deployment/status, run, attempt and commit,
the retained archive ID/digest, and digests of the verified live history.
`history_baseline.seal` binds it to the final built `artifact.tar` SHA-256 and
exact producer repository workflow/run/attempt/commit context. Package exactly
`artifact.tar` and `history-baseline.json` together in an authenticated Actions
artifact. Do not put the receipt in the public report tree.

The single pre-deployment gate is `src/history_baseline.py`. It accepts the
downloaded bundle, authenticated artifact ID, and expected producer context from
trusted job outputs, never solely from the receipt. It verifies GitHub's bundle
digest and producer, the receipt/tar binding, the current actual Pages success
identity and live history, then checks success identity again. A newer success
on the same SHA is still a different baseline and is refused. Missing or
unverifiable evidence is refused. The gate performs no publishing operation.

## Required thin-slice integration, not implemented here

1. Inventory **all** automatic and manual production writers for the target
   Pages site. Every writer must enter one shared publication concurrency group.
   A lock on only one workflow does not protect it from the others.
2. Build/seal/upload the candidate and carry its exact artifact ID, producer
   run/attempt/commit/workflow and final tar digest through trusted outputs.
3. In the existing deploy job, while continuously holding that sole publication
   lock, download the authenticated bundle, run the gate, and immediately call
   the existing deploy action on that exact artifact. Any gate failure stops
   deployment. Do not release/reacquire the lock between validation and deploy.
4. Independently test two stale builds, including two runs on the same SHA:
   the first publishes, the second must refuse. A later attempt must rebuild
   from the new baseline rather than reset history.

Do not add a same-group inner lock underneath an outer workflow lock: that can
self-deadlock. This prototype does not change or remove caller locks. GitHub
read APIs do not attest that this process owns the exclusive lock; workflow
integration and review must establish it. Until that integration is verified,
no caller may opt in. The validator cannot prevent publication by a writer
outside the lock.

Open integration checks: whether the Pages artifact service accepts the paired
receipt/tar bundle unchanged, hosted artifact identity/attempt wiring, locked
handoff behavior, and all-writer coverage. No production deploy, reset or retry
is part of this prototype.


## Historical Unitree G1 archive format

Only `Living-Proof-Labs/livingproof-unitree-g1` accepts
`repository-manual-vX.Y.Z-RUN.ATTEMPT` from its exact successful
`deploy-manual / deploy` job in the protected `release.yml` chain. Its
immutable stable tag must resolve to that deployed commit. The historical
`build.json` has no workflow URL, so match its release tag, version and
canonical release URL along with the already-bound clean commit, run, attempt,
and byte-identical live public identity. Other repositories still require the
original archive name and workflow URL. These format checks do not opt G1 in,
relax archive validation, or replace sealing and locked pre-deployment review.


Evaluator Scenario accepts `docs-FULL_SOURCE_SHA-ATTEMPT` only from the
successful `deploy` job of its main-push `verify.yml` deployment. The
archive name must match that authenticated deployed commit and attempt exactly.
Scenario already has the ordinary workflow URL in `build.json` and retains
all ordinary live byte and structure checks.
