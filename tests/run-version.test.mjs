// SPDX-License-Identifier: Apache-2.0
// #118: the reporter image has no git, so the site step passes no --git-dir and the
// Action looks up no tag either. The run already knows its version (INPUT_VERSION,
// from the version job): run.json's commit record keeps the SHA and records that
// version as the release tag, which the reporter shows on the run page. No version,
// no tag.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { collectReports } from '../src/collect.mjs';
import { runFixtureCli } from '../src/fixture-run.mjs';
import { writePlan } from '../src/plan.mjs';
import * as report from '../src/report.mjs';

const repoRoot = path.resolve(import.meta.dirname, '..');
const read = (file) => readFileSync(path.join(repoRoot, file), 'utf8');
const venvBin = path.join(repoRoot, '.venv', 'bin');
const python = existsSync(path.join(venvBin, 'python')) ? path.join(venvBin, 'python') : 'python3';
const reporterPath = `${venvBin}${path.delimiter}${process.env.PATH ?? ''}`;
const SHA = '0123456789abcdef0123456789abcdef01234567';

function record(version) {
  const item = { robot: { repository: 'o/r', ref: SHA }, id: 'v', path: 'v.toml', provenance: [] };
  const summary = { capability: 'c', system: { id: 's' }, grade: 'PASS', k: 1, n: 1 };
  return report.buildRunRecord({ item, configuration: 'stock', summary, env: {}, version });
}

test("run.json's commit record keeps the SHA and records the run's version", () => {
  assert.deepEqual(record('1.4.2').commit, {
    sha: SHA,
    url: `https://github.com/o/r/commit/${SHA}`,
    tag: 'v1.4.2',
  });
  assert.equal(record('v1.4.2').commit.tag, 'v1.4.2');
  for (const none of ['', undefined, '1.4', 'nightly', '1.4.2-rc.1']) {
    const commit = record(none).commit;
    assert.equal(commit.sha, SHA);
    assert.equal(Object.hasOwn(commit, 'tag'), false, JSON.stringify(none));
  }
});

test('no git tag lookup is left in the Action', () => {
  assert.equal(Object.hasOwn(report, 'releaseTag'), false);
  assert.doesNotMatch(read('src/report.mjs'), /--points-at|INPUT_CALLER_ROOT/);
  assert.doesNotMatch(read('.github/workflows/report.yml'), /fetch-tags/);
  assert.doesNotMatch(read('action.yml'), /INPUT_CALLER_ROOT/);
  assert.equal(read('src/site_action.py').includes('--git-dir'), false);
});

function htmlFiles(directory) {
  return readdirSync(directory, { withFileTypes: true, recursive: true })
    .filter((entry) => entry.isFile() && entry.name.endsWith('.html'))
    .map((entry) => path.join(entry.parentPath, entry.name));
}

test("a versioned run's page shows its release", async () => {
  const tempRoot = mkdtempSync(path.join(tmpdir(), 'vra-run-version-'));
  try {
    const baseEnv = {
      ...process.env,
      GITHUB_REPOSITORY: 'Living-Proof-Labs/verification-reports-action',
      GITHUB_SHA: SHA,
      GITHUB_RUN_ID: '91',
      VERIFICATION_CREATED: '2026-11-30T03:00:00Z',
      INPUT_DEFINITIONS: 'tests/fixtures/robot/verifications/*.toml',
      INPUT_VERSION: '1.4.2',
      INPUT_REPOSITORY: '',
      INPUT_REF: '',
      WORKFLOW_REPOSITORY: 'Living-Proof-Labs/verification-reports-action',
    };
    const planPath = path.join(tempRoot, 'plan.json');
    const planned = await writePlan(
      { ...baseEnv, INPUT_PLAN_PATH: planPath, GITHUB_OUTPUT: path.join(tempRoot, 'plan.out') },
      repoRoot
    );
    const stage = path.join(tempRoot, 'stage');
    for (const item of planned.plan.definitions) {
      runFixtureCli(
        {
          ...baseEnv,
          INPUT_PLAN_PATH: planPath,
          INPUT_DEFINITION: item.path,
          INPUT_OUTPUT_DIR: path.join(stage, `vra-fixture-${item.id}`),
        },
        repoRoot
      );
    }
    const collected = path.join(tempRoot, 'verification-report');
    collectReports(
      {
        ...baseEnv,
        INPUT_PLAN_PATH: planPath,
        INPUT_OUTPUT_DIR: collected,
        INPUT_FIXTURE_ROOT: stage,
        INPUT_VERIFIER_ROOT: path.join(tempRoot, 'no-verifier'),
        GITHUB_OUTPUT: path.join(tempRoot, 'collect.out'),
      },
      tempRoot
    );
    const reports = path.join(tempRoot, 'docs', 'reports');
    execFileSync(python, ['src/site_action.py'], {
      cwd: repoRoot,
      env: {
        ...baseEnv,
        PATH: reporterPath,
        INPUT_RUNS_DIR: collected,
        INPUT_OUTPUT_DIR: reports,
        INPUT_RESTORE_HISTORY: 'false',
        INPUT_UPLOAD_ARTIFACT: 'false',
        GITHUB_EVENT_NAME: 'push',
        GITHUB_WORKSPACE: tempRoot,
        GITHUB_OUTPUT: path.join(tempRoot, 'site.out'),
      },
      encoding: 'utf8',
    });
    const pages = htmlFiles(reports).filter((file) => readFileSync(file, 'utf8').includes('title="Release v1.4.2"'));
    assert.ok(pages.length > 0, 'a run page shows Release v1.4.2');
  } finally {
    rmSync(tempRoot, { recursive: true, force: true });
  }
});
