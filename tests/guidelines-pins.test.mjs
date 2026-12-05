// SPDX-License-Identifier: Apache-2.0
// Living-Proof-Labs/.github#208: Renovate never ran here, so the shared
// collaboration-guidelines pins stayed at v9.9.10 while the fleet moved on.
// These checks keep every guidelines reference on one released version, no
// older than the release this repository was last brought up to, and keep the
// shapes Renovate's renovate-config, github-actions and guidelines custom
// managers update.
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import test from 'node:test';

const read = path => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');
const MINIMUM = 'v9.20.0';
const SEMVER = /^v(\d+)\.(\d+)\.(\d+)$/;
const SHARED_PRESET = /^github>Living-Proof-Labs\/collaboration-guidelines:renovate-(?:preset|batching)(?:[#/]|$)/i;
const RELEASED_PRESET = /^github>Living-Proof-Labs\/collaboration-guidelines:renovate-(?:preset|batching\/leaves)#(v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))$/;

function presetVersion(renovate) {
  const entries = (renovate.extends ?? []).filter(entry => SHARED_PRESET.test(entry));
  assert.equal(entries.length, 1, 'extend the shared preset exactly once');
  const match = entries[0].match(RELEASED_PRESET);
  assert.ok(match && match[0] === entries[0], 'pin the baseline or Leaves preset to a released tag');
  return match[1];
}

function compare(a, b) {
  const [x, y] = [a, b].map(v => {
    const m = v.match(SEMVER);
    assert.ok(m, `${v} is not a released vX.Y.Z tag`);
    return m.slice(1).map(Number);
  });
  for (let i = 0; i < 3; i += 1) if (x[i] !== y[i]) return x[i] - y[i];
  return 0;
}

function references() {
  const renovate = JSON.parse(read('renovate.json'));
  const refs = [{ where: 'renovate.json extends', version: presetVersion(renovate) }];
  const agents = read('AGENTS.md').match(
    /<!-- renovate: guidelines -->\r?\n\[collaboration-guidelines (v[^\]]+)\]\(https:\/\/github\.com\/Living-Proof-Labs\/collaboration-guidelines\/blob\/(v[^/]+)\/AGENTS\.md\)/
  );
  assert.ok(agents, 'AGENTS.md must keep the renovate: guidelines marker and link');
  refs.push({ where: 'AGENTS.md label', version: agents[1] });
  refs.push({ where: 'AGENTS.md link', version: agents[2] });
  for (const file of readdirSync(new URL('../.github/workflows/', import.meta.url))) {
    if (!/\.ya?ml$/.test(file)) continue;
    const text = read(`.github/workflows/${file}`);
    for (const line of text.split('\n')) {
      if (!line.includes('Living-Proof-Labs/collaboration-guidelines/')) continue;
      if (!/^\s*uses:/.test(line)) continue;
      const m = line.match(/@([0-9a-f]{40}) # (v\d+\.\d+\.\d+)\s*$/);
      assert.ok(m, `${file}: pin the shared workflow by commit with a "# vX.Y.Z" comment: ${line.trim()}`);
      refs.push({ where: `${file} uses`, version: m[2], sha: m[1] });
    }
  }
  return refs;
}

test('renovate.json extends the released shared preset', () => {
  const renovate = JSON.parse(read('renovate.json'));
  presetVersion(renovate);
  if (renovate.enabledManagers) {
    for (const manager of ['renovate-config', 'github-actions', 'custom.regex']) {
      assert.ok(renovate.enabledManagers.includes(manager), `local enabledManagers must keep ${manager}`);
    }
  }
});

test('accepts one exact stable baseline or Leaves preset', () => {
  const remote = 'github>Living-Proof-Labs/collaboration-guidelines:';
  const baseline = `${remote}renovate-preset#v9.21.0`;
  const leaves = `${remote}renovate-batching/leaves#v9.21.0`;
  for (const entry of [baseline, leaves]) {
    assert.equal(presetVersion({ extends: ['config:recommended', entry] }), 'v9.21.0');
  }
  for (const entries of [[], [baseline, leaves], [leaves, leaves]]) {
    assert.throws(() => presetVersion({ extends: entries }), /exactly once/);
  }
  for (const invalid of [
    `${remote}renovate-batching/roots#v9.21.0`,
    `${remote}renovate-batching/leaves#main`,
    `${remote}renovate-batching/leaves#${'a'.repeat(40)}`,
    `${remote}renovate-preset#v9.21`,
    `${remote}renovate-preset#v09.21.0`,
    `${leaves}\n`,
  ]) {
    assert.throws(() => presetVersion({ extends: [invalid] }), /released tag/);
  }
});

test('every collaboration-guidelines reference names one version', () => {
  const refs = references();
  assert.ok(refs.filter(r => r.where.endsWith('uses')).length >= 3, 'expected the docs, release and verify pins');
  const versions = new Set(refs.map(r => r.version));
  assert.equal(versions.size, 1, `guidelines pins disagree: ${JSON.stringify(refs)}`);
  const shas = new Set(refs.filter(r => r.sha).map(r => r.sha));
  assert.equal(shas.size, 1, `one version must mean one commit: ${[...shas].join(', ')}`);
});

test(`guidelines pins are no older than ${MINIMUM}`, () => {
  for (const ref of references()) {
    assert.ok(compare(ref.version, MINIMUM) >= 0, `${ref.where} is at ${ref.version}, older than ${MINIMUM}`);
  }
});
