// SPDX-License-Identifier: Apache-2.0
// Release-first on main (#142). collaboration-guidelines docs/releases.md L99-103:
// verification gates `release`, `release` tags main first, and every job that builds,
// packages, or deploys a versioned artifact on main depends on `release` and uses its
// `version`, `git-tag` and `commit`. L174-180: no forecast on a normal main push.
// The published G1 report is therefore run after the release, from its outputs.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { versionRuns } from '../tools/verification-gate.mjs';

const read = (name) => readFileSync(new URL(`../.github/workflows/${name}`, import.meta.url), 'utf8');
const verifyYml = read('verify.yml');
const docsYml = read('docs.yml');
const releaseYml = read('release.yml');
const G1_COMMIT = 'd554c8243a12849dc7fe8acc1921bb3d4e5239a7';

function job(text, name) {
  const at = text.indexOf(`\n  ${name}:\n`);
  assert.ok(at !== -1, `job ${name} missing`);
  const body = text.slice(at + name.length + 5);
  const end = body.search(/\n  [\w-]+:\n/);
  return end === -1 ? body : body.slice(0, end + 1);
}

function condition(block) {
  const found = block.match(/^ {4}if: (?:>-\n((?: {6}.*\n)+)|(.+)\n)/m);
  assert.ok(found, block.slice(0, 200));
  return (found[1] ?? found[2]).split(/\s+/).join(' ').trim();
}

test('a main push runs no version forecast', () => {
  assert.equal(condition(job(verifyYml, 'version')), "github.event_name == 'pull_request' && github.base_ref == 'main'");
  assert.equal(versionRuns('push'), false);
  assert.equal(versionRuns('pull_request', 'main'), true);
  assert.equal(versionRuns('merge_group'), false);
  // The Verify smoke checks expect a version only for pull requests into main.
  assert.doesNotMatch(verifyYml, /GITHUB_EVENT_NAME" = "push" \] && \[ "\$GITHUB_REF" = "refs\/heads\/main"/);
});

test('the published G1 report runs after the release, from its version', () => {
  const g1 = job(docsYml, 'g1-report');
  assert.match(condition(g1), /inputs\.release_version != ''/);
  assert.match(condition(g1), /github\.ref == 'refs\/heads\/main'/);
  assert.match(g1, /^ {4}uses: \.\/\.github\/workflows\/report\.yml$/m);
  assert.match(g1, /^ {6}version: \$\{\{ inputs\.release_version \}\}$/m);
  assert.match(g1, /^ {6}definitions: tests\/smoke\/g1\/\*\.toml$/m);
  assert.match(g1, /^ {6}repository: Living-Proof-Labs\/livingproof-unitree-g1$/m);
  assert.match(g1, new RegExp(`^ {6}ref: ${G1_COMMIT}$`, 'm'));
  assert.match(g1, /^ {6}artifact-name: g1-verification-report$/m);
  assert.match(g1, /^ {6}evaluators: evaluators\.yml$/m);
  assert.match(g1, /^ {6}pull-requests: write$/m);
});

test('production publishes the report from this run, not a pre-release Verify run', () => {
  const production = job(docsYml, 'production');
  assert.match(production, /^ {4}needs: g1-report$/m);
  assert.match(condition(production), /needs\.g1-report\.result == 'success'/);
  assert.doesNotMatch(docsYml, /verify-run|workflow_run|--workflow verify\.yml/);
  const download = production.slice(production.indexOf('name: Download the released G1 report'));
  assert.match(download, /name: g1-verification-report\n/);
  assert.doesNotMatch(download.slice(0, download.indexOf('\n      - ', 1)), /run-id:/);
});

test('the docs deploy runs only when this push published v<version> at github.sha', () => {
  const deploy = job(releaseYml, 'deploy-docs');
  assert.match(deploy, /^ {4}needs: release$/m);
  const gate = condition(deploy);
  for (const term of [
    "needs.release.outputs.published == 'true'",
    "needs.release.outputs.version != ''",
    "needs.release.outputs.git-tag == format('v{0}', needs.release.outputs.version)",
    'needs.release.outputs.commit == github.sha',
  ]) {
    assert.ok(gate.includes(term), term);
  }
  assert.match(deploy, /^ {6}pull-requests: write$/m);
  assert.match(deploy, /^ {6}release_version: \$\{\{ needs\.release\.outputs\.version \}\}$/m);
  assert.match(deploy, /^ {6}release_commit: \$\{\{ needs\.release\.outputs\.commit \}\}$/m);
});
