// SPDX-License-Identifier: Apache-2.0
// #92: the site action's github-token input defaults to the workflow's read-only token, and no
// workflow step builds a reports section with a different one. The docs deploy (docs.yml) relies
// on the default; its bytes are pinned in config/viewers/publication.json, so the default is
// what carries the token to the viewer-release lookups on api.github.com.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');

function siteSteps(file) {
  const steps = read(`.github/workflows/${file}`).split(/\n {6}- /).slice(1);
  return steps.filter((step) => /\n {8}uses: \.\/site\s*\n/.test(step));
}

test('the site action defaults github-token to github.token and passes it to the script', () => {
  const action = read('site/action.yml');
  const input = action.match(/^ {2}github-token:\n((?: {4}.*\n)+)/m);
  assert.ok(input, 'site/action.yml has no github-token input');
  assert.match(input[1], /default: \$\{\{ github\.token \}\}/);
  assert.match(action, /INPUT_GITHUB_TOKEN: \$\{\{ inputs\.github-token \}\}/);
});

for (const file of ['docs.yml', 'verify.yml']) {
  test(`${file}: no site step overrides github-token with anything but github.token`, () => {
    const steps = siteSteps(file);
    assert.ok(steps.length > 0, `${file} has no ./site step`);
    for (const step of steps) {
      for (const line of step.split('\n').filter((l) => /^\s+github-token:/.test(l))) {
        assert.match(line, /github-token: \$\{\{ github\.token \}\}\s*$/);
      }
      assert.doesNotMatch(step, /secrets\./);
    }
  });
}

test('the guard sees every site step: docs has one and verify has two', () => {
  assert.equal(siteSteps('docs.yml').length, 1);
  assert.equal(siteSteps('verify.yml').length, 2);
});
