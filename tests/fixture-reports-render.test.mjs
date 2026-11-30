// SPDX-License-Identifier: Apache-2.0
// #131: fixture runs carry real reporter output, rendered from a hand-written bundle at run
// time, so the reporter's own commands work on every fixture report.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { writePlan } from '../src/plan.mjs';
import { runFixtureCli } from '../src/fixture-run.mjs';

const repo = fileURLToPath(new URL('..', import.meta.url));
const CALLER = 'Living-Proof-Labs/verification-reports-action';

function env(overrides) {
  return {
    ...process.env,
    GITHUB_REPOSITORY: CALLER,
    GITHUB_SHA: '0123456789abcdef0123456789abcdef01234567',
    GITHUB_RUN_ID: '131',
    VERIFICATION_CREATED: '2026-11-30T00:00:00Z',
    INPUT_DEFINITIONS: 'tests/fixtures/robot/verifications/*.toml',
    INPUT_VERSION: '9.9.9',
    INPUT_REPOSITORY: '',
    INPUT_REF: '',
    WORKFLOW_REPOSITORY: CALLER,
    ...overrides,
  };
}

function reporter() {
  const venv = path.join(repo, '.venv/bin/livingproof-capability-report');
  return existsSync(venv) ? venv : 'livingproof-capability-report';
}

test('render --format html succeeds on each fixture report', async () => {
  const tempRoot = mkdtempSync(path.join(tmpdir(), 'vra-fixture-render-'));
  try {
    const planPath = path.join(tempRoot, 'plan.json');
    const planned = await writePlan(
      env({ INPUT_PLAN_PATH: planPath, GITHUB_OUTPUT: path.join(tempRoot, 'plan-out.txt') }),
      repo
    );
    const ids = planned.plan.definitions.map((item) => item.id).sort();
    assert.deepEqual(ids, ['fixture-hallway', 'fixture-scenario']);
    for (const item of planned.plan.definitions) {
      const outputDir = path.join(tempRoot, item.id);
      runFixtureCli(
        env({ INPUT_PLAN_PATH: planPath, INPUT_DEFINITION: item.path, INPUT_OUTPUT_DIR: outputDir }),
        repo
      );
      const report = path.join(outputDir, item.id, 'stock', 'report.json');
      const html = path.join(tempRoot, `${item.id}.html`);
      execFileSync(reporter(), ['render', report, '--format', 'html', '-o', html], { stdio: 'pipe' });
      assert.ok(existsSync(html), `${item.id}: reporter wrote no HTML`);
    }
  } finally {
    rmSync(tempRoot, { recursive: true, force: true });
  }
});

test('fixtures commit their hand-written bundle, not rendered report files', () => {
  for (const id of ['fixture-hallway', 'fixture-scenario']) {
    const expected = path.join(repo, 'tests/fixtures/robot/expected', id, 'stock');
    assert.ok(existsSync(path.join(expected, 'bundle.json')), `${id}: bundle.json`);
    for (const name of ['report.html', 'report.json', 'report.md', 'report.txt']) {
      assert.equal(existsSync(path.join(expected, name)), false, `${id}/stock/${name} is committed`);
    }
  }
});
