// SPDX-License-Identifier: Apache-2.0
// #92: every workflow step that builds a reports section passes the workflow's read-only
// token to the site action, which sends it to api.github.com on the viewer-release lookups.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const files = ['docs.yml', 'verify.yml'];

function siteSteps(file) {
  const text = readFileSync(new URL(`../.github/workflows/${file}`, import.meta.url), 'utf8');
  const steps = text.split(/\n {6}- /).slice(1);
  return steps.filter((step) => /\n {8}uses: \.\/site\s*\n/.test(step));
}

for (const file of files) {
  test(`${file}: each site step passes github.token as github-token`, () => {
    const steps = siteSteps(file);
    assert.ok(steps.length > 0, `${file} has no ./site step`);
    for (const step of steps) {
      assert.match(step, /\n {10}github-token: \$\{\{ github\.token \}\}\n/, step.slice(0, 200));
      assert.doesNotMatch(step, /secrets\./);
    }
  });
}

test('the guard sees every site step: docs has one and verify has two', () => {
  assert.equal(siteSteps('docs.yml').length, 1);
  assert.equal(siteSteps('verify.yml').length, 2);
});
