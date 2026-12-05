// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { VERIFIER_OWNER, VERIFIER_WORKFLOW_SHA, VERIFIER_WORKFLOW_TAG } from '../src/definitions.mjs';

// A verifier bump moves every site that names the release together, or Renovate's pull request
// fails the consistency checks and needs hand edits. These tests read renovate.json as Renovate
// does and check that the custom manager finds every site that names the pinned SHA, outside
// the `uses:` lines that Renovate's GitHub Actions manager reads.
const ROOT = new URL('../', import.meta.url);
const config = JSON.parse(readFileSync(new URL('renovate.json', ROOT), 'utf8'));
const manager = config.customManagers.find((entry) => entry.depNameTemplate === VERIFIER_OWNER);

function files(directory) {
  return readdirSync(new URL(directory, ROOT)).flatMap((name) => {
    const relative = path.posix.join(directory, name);
    return statSync(new URL(relative, ROOT)).isDirectory() ? files(relative) : [relative];
  });
}

const SCANNED = [
  ...['src', 'docs', '.github', 'tests/smoke'].flatMap((directory) => files(directory)),
  'README.md',
  'AGENTS.md',
  'action.yml',
];

const managed = (file) =>
  manager.managerFilePatterns.some((pattern) => new RegExp(pattern.slice(1, -1)).test(file));

function sites(file, text) {
  if (!managed(file)) return [];
  return manager.matchStrings.flatMap((source) =>
    [...text.matchAll(new RegExp(source, 'g'))].map((match) => ({
      start: match.index,
      end: match.index + match[0].length,
      ...match.groups,
    }))
  );
}

const USES = new RegExp(
  `uses: ${VERIFIER_OWNER}/\\.github/workflows/[a-z-]+\\.yml@${VERIFIER_WORKFLOW_SHA} # ${VERIFIER_WORKFLOW_TAG.replaceAll('.', '\\.')}`,
  'g'
);

test('the verifier custom manager is one regex manager on the verifier release tags', () => {
  assert.ok(manager, 'renovate.json has a custom manager for the verifier');
  assert.equal(manager.customType, 'regex');
  assert.equal(manager.datasourceTemplate, 'github-tags');
  for (const source of manager.matchStrings) {
    assert.match(source, /\(\?<currentValue>/);
  }
});

test('every matchString of the verifier manager finds a site that names the pinned release', () => {
  for (const source of manager.matchStrings) {
    const matches = SCANNED.flatMap((file) => {
      const text = readFileSync(new URL(file, ROOT), 'utf8');
      return managed(file) ? [...text.matchAll(new RegExp(source, 'g'))].map((match) => match.groups) : [];
    });
    assert.ok(matches.length > 0, `no file matches ${source}`);
    for (const groups of matches) {
      assert.equal(groups.currentValue, VERIFIER_WORKFLOW_TAG, `${source} read another tag`);
      if (groups.currentDigest !== undefined) {
        assert.equal(groups.currentDigest, VERIFIER_WORKFLOW_SHA, `${source} read another commit`);
      }
    }
  }
});

test('the pinned verifier commit is named only where Renovate moves it', () => {
  let named = 0;
  for (const file of SCANNED) {
    const text = readFileSync(new URL(file, ROOT), 'utf8');
    const covered = [...sites(file, text), ...[...text.matchAll(USES)].map((match) => ({ start: match.index, end: match.index + match[0].length }))];
    let at = text.indexOf(VERIFIER_WORKFLOW_SHA);
    while (at !== -1) {
      named += 1;
      assert.ok(
        covered.some((site) => site.start <= at && at < site.end),
        `${file} names the pinned verifier commit where no Renovate manager would move it (offset ${at})`
      );
      at = text.indexOf(VERIFIER_WORKFLOW_SHA, at + 1);
    }
  }
  assert.ok(named > 0, 'the scan found the pinned commit');
});
