// SPDX-License-Identifier: Apache-2.0
// Health is dropped from the Action (#116), so its docs do not name it (#137). New
// evaluator authors start from the contract docs and the mock evaluators instead.
import assert from 'node:assert/strict';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('..', import.meta.url));
const HEALTH = /\bhealth\b/i;

function markdownFiles(relative) {
  const absolute = path.join(root, relative);
  if (!statSync(absolute).isDirectory()) return relative.endsWith('.md') ? [relative] : [];
  return readdirSync(absolute).flatMap((name) => markdownFiles(path.join(relative, name)));
}

test('README.md and docs/ do not name the Health evaluator', () => {
  const named = [];
  for (const file of ['README.md', ...markdownFiles('docs')]) {
    readFileSync(path.join(root, file), 'utf8')
      .split('\n')
      .forEach((line, index) => {
        if (HEALTH.test(line)) named.push(`${file}:${index + 1}: ${line.trim()}`);
      });
  }
  assert.deepEqual(named, []);
});

test('the Health check still sees a returning Health line', () => {
  assert.ok(HEALTH.test('Scenario, Run Integrity and Health alike'));
  assert.ok(HEALTH.test('the Health example'));
  assert.ok(!HEALTH.test('how healthy the robot was throughout'));
});
