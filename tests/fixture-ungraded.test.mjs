// SPDX-License-Identifier: Apache-2.0
// #152 (done criterion of #143): a fixture whose only result is an advisory mock and that
// has no grade runs through the fixture path with the real pinned reporter. The Action
// publishes the run and writes no outcome or grade.
import assert from 'node:assert/strict';
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { runAction } from '../src/run.mjs';

const FIXTURE = fileURLToPath(new URL('./fixtures/ungraded/', import.meta.url));
// The fixture path runs only for this repository's own tests/fixtures/robot definitions.
const CALLER = 'Living-Proof-Labs/verification-reports-action';
const SHA = '0123456789abcdef0123456789abcdef01234567';

test('runAction publishes an ungraded advisory-only fixture with the pinned reporter, with no outcome or grade', () => {
  const root = mkdtempSync(path.join(tmpdir(), 'vra-fixture-ungraded-'));
  try {
    cpSync(path.join(FIXTURE, 'verifications'), path.join(root, 'tests/fixtures/robot/verifications'), {
      recursive: true,
    });
    cpSync(path.join(FIXTURE, 'expected'), path.join(root, 'tests/fixtures/robot/expected'), { recursive: true });
    const outputDir = path.join(root, 'out');
    const githubOutput = path.join(root, 'github-output.txt');
    const result = runAction(
      {
        ...process.env,
        GITHUB_REPOSITORY: CALLER,
        GITHUB_SHA: SHA,
        GITHUB_RUN_ID: '5',
        GITHUB_SERVER_URL: 'https://github.com',
        VERIFICATION_CREATED: '2026-12-01T00:00:00Z',
        INPUT_DEFINITIONS: 'tests/fixtures/robot/verifications/*.toml',
        INPUT_OUTPUT_DIR: outputDir,
        INPUT_VERSION: '1.2.3',
        INPUT_REPOSITORY: '',
        INPUT_REF: '',
        WORKFLOW_REPOSITORY: CALLER,
        GITHUB_OUTPUT: githubOutput,
      },
      root
    );
    assert.equal(result.status, 'ok');
    assert.deepEqual(Object.keys(result.outputs).sort(), ['report-path', 'status']);
    const written = readFileSync(githubOutput, 'utf8');
    assert.doesNotMatch(written, /^grades?[=<]/m);
    const directory = path.join(outputDir, 'fixture-ungraded', 'stock');
    for (const name of ['report.html', 'report.md', 'report.json', 'report.txt', 'SHA256SUMS', 'run.json']) {
      assert.equal(existsSync(path.join(directory, name)), true, name);
    }
    const report = JSON.parse(readFileSync(path.join(directory, 'report.json'), 'utf8'));
    assert.deepEqual(report.decisions, []);
    for (const summary of report.summaries ?? []) assert.equal(Object.hasOwn(summary, 'grade'), false);
    assert.ok(report.source_bundle.assessment.advisory_results['example-advisory']);
    const run = JSON.parse(readFileSync(path.join(directory, 'run.json'), 'utf8'));
    assert.equal(Object.hasOwn(run, 'outcome'), false);
    assert.match(readFileSync(path.join(directory, 'report.html'), 'utf8'), /evaluator-example-advisory/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
