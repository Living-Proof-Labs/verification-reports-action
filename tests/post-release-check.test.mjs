// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const text = readFileSync(new URL('../.github/workflows/post-release-check.yml', import.meta.url), 'utf8');
const releaseYml = readFileSync(new URL('../.github/workflows/release.yml', import.meta.url), 'utf8');

test('every successful Release run on main is read back for Latest, the semantic-release bump and the live manual', () => {
  assert.match(text, /^on:\n {2}workflow_run:\n {4}workflows: \[Release\]\n {4}types: \[completed\]\n {4}branches: \[main\]$/m);
  assert.match(releaseYml, /^name: Release$/m);
  for (const condition of [
    "github.event.workflow_run.event == 'workflow_run'",
    "github.event.workflow_run.head_branch == 'main'",
    'github.event.workflow_run.head_repository.full_name == github.repository',
    "github.event.workflow_run.conclusion == 'success'",
  ]) {
    assert.ok(text.includes(condition), `missing condition ${condition}`);
  }
  assert.match(text, /ref: \$\{\{ github\.event\.workflow_run\.head_sha \}\}\n\s+fetch-depth: 0\n\s+persist-credentials: false/);
});

test('the check reads the release tag at the released commit and says so when there is none', () => {
  assert.match(text, /git tag --points-at HEAD --list 'v\[0-9\]\*'/);
  assert.match(text, /nothing to check/);
  assert.match(text, /\^v\(0\|\[1-9\]\[0-9\]\*\)/);
});

test('the shared action is called by a full SHA with a tag comment, with the commit, version and live manual', () => {
  const step = text.match(/- if: \$\{\{ steps\.release\.outputs\.version != '' \}\}\n\s+uses: (\S+) # (v\d+\.\d+\.\d+)\n([\s\S]*)$/);
  assert.ok(step, 'action step not found');
  assert.match(step[1], /^Living-Proof-Labs\/\.github\/actions\/post-release-check@[0-9a-f]{40}$/);
  assert.match(step[3], /version: \$\{\{ steps\.release\.outputs\.version \}\}/);
  assert.match(step[3], /commit: \$\{\{ github\.event\.workflow_run\.head_sha \}\}/);
  assert.match(step[3], /manual-url: https:\/\/docs\.livingprooflabs\.com\/verification-reports-action\/\n/);
  assert.match(step[3], /expect: \|\n\s+source_commit=\{commit\}\n\s+release_tag=\{tag\}\n/);
});

test('the check is read-only, uses no secret and never ignores a failure', () => {
  assert.match(text, /^permissions:\n {2}contents: read$/m);
  assert.doesNotMatch(text, /secrets\.|continue-on-error|contents: write/);
});
