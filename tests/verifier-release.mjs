// SPDX-License-Identifier: Apache-2.0
import { createHash } from 'node:crypto';
import { VERIFIER_OWNER, VERIFIER_WORKFLOW_SHA, VERIFIER_WORKFLOW_TAG } from '../src/definitions.mjs';
import { VERIFIER_IMAGE } from '../src/provenance.mjs';

/**
 * The capability-verifier release record the offline tests resolve against.
 *
 * Production reads the real record at plan time, from the GitHub API and the registry. The
 * tests stand in for that read, so the record is built here from the pins under test and not
 * kept as a file named for one release: a verifier bump moves the constants, and this record
 * moves with them without a hand edit. The shape is a release-please record: the changelog
 * commit in the notes is not the commit the tag peels to, so a test that takes the notes'
 * commit for the tag's commit fails.
 */
export function verifierRelease() {
  const version = VERIFIER_WORKFLOW_TAG.replace(/^v/, '');
  const digest = `sha256:${createHash('sha256').update(`${VERIFIER_IMAGE}:${version}`).digest('hex')}`;
  const changelogCommit = createHash('sha1').update(`changelog ${VERIFIER_WORKFLOW_SHA}`).digest('hex');
  return {
    repository: VERIFIER_OWNER,
    tag: VERIFIER_WORKFLOW_TAG,
    target_commitish: 'main',
    tagCommit: VERIFIER_WORKFLOW_SHA,
    tagObjectType: 'commit',
    changelogCommit,
    image: VERIFIER_IMAGE,
    digest,
    body: [
      `## [${version}](https://github.com/${VERIFIER_OWNER}/compare/previous...${VERIFIER_WORKFLOW_TAG}) (2026-01-01)`,
      '',
      '### build',
      '',
      `* **deps:** a change ([${changelogCommit.slice(0, 7)}](https://github.com/${VERIFIER_OWNER}/commit/${changelogCommit}))`,
      '',
      '',
      '## Hallway image (linux/amd64, linux/arm64 index)',
      '',
      `\`${VERIFIER_IMAGE}:${version}@${digest}\``,
      ''
    ].join('\n')
  };
}
