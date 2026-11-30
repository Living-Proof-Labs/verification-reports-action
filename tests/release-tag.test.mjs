// SPDX-License-Identifier: Apache-2.0
// #118: the reporter image has no git, so the site step no longer passes --git-dir.
// The Action looks up the release tag on the run's commit in the caller checkout
// (INPUT_CALLER_ROOT) and writes it into run.json as commit.tag, which the reporter
// shows on the run's page.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { collectReports } from '../src/collect.mjs';
import { runFixtureCli } from '../src/fixture-run.mjs';
import { writePlan } from '../src/plan.mjs';

const repoRoot = path.resolve(import.meta.dirname, '..');
const venvBin = path.join(repoRoot, '.venv', 'bin');
const python = existsSync(path.join(venvBin, 'python')) ? path.join(venvBin, 'python') : 'python3';
const reporterPath = `${venvBin}${path.delimiter}${process.env.PATH ?? ''}`;

function git(cwd, ...args) {
  return execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@example.com', ...args], {
    cwd,
    encoding: 'utf8',
  }).trim();
}

function taggedCheckout(root) {
  const caller = path.join(root, 'caller');
  mkdirSync(caller);
  git(caller, 'init', '-q');
  git(caller, 'commit', '-q', '--allow-empty', '-m', 'first');
  git(caller, 'tag', 'v1.4.1');
  git(caller, 'tag', 'nightly');
  git(caller, 'tag', '-a', 'v1.4.2', '-m', 'v1.4.2');
  return { caller, sha: git(caller, 'rev-parse', 'HEAD') };
}

function htmlFiles(directory) {
  return readdirSync(directory, { withFileTypes: true, recursive: true })
    .filter((entry) => entry.isFile() && entry.name.endsWith('.html'))
    .map((entry) => path.join(entry.parentPath, entry.name));
}

function runRecords(directory) {
  return readdirSync(directory, { withFileTypes: true, recursive: true })
    .filter((entry) => entry.isFile() && entry.name === 'run.json')
    .map((entry) => JSON.parse(readFileSync(path.join(entry.parentPath, entry.name), 'utf8')));
}

async function build(tempRoot, { sha, callerRoot }) {
  const baseEnv = {
    ...process.env,
    GITHUB_REPOSITORY: 'Living-Proof-Labs/verification-reports-action',
    GITHUB_SHA: sha,
    GITHUB_RUN_ID: '91',
    VERIFICATION_CREATED: '2026-11-30T03:00:00Z',
    INPUT_DEFINITIONS: 'tests/fixtures/robot/verifications/*.toml',
    INPUT_VERSION: '',
    INPUT_REPOSITORY: '',
    INPUT_REF: '',
    INPUT_CALLER_ROOT: callerRoot,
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
  return { collected, reports };
}

test("a tagged commit's page shows its tag", async () => {
  const tempRoot = mkdtempSync(path.join(tmpdir(), 'vra-release-tag-'));
  try {
    const { caller, sha } = taggedCheckout(tempRoot);
    const { collected, reports } = await build(tempRoot, { sha, callerRoot: caller });
    const records = runRecords(collected);
    assert.equal(records.length, 2);
    for (const record of records) {
      assert.equal(record.commit.sha, sha);
      assert.equal(record.commit.tag, 'v1.4.2', 'the highest release tag on the commit, peeled');
    }
    const pages = htmlFiles(reports).filter((file) => readFileSync(file, 'utf8').includes('title="Release v1.4.2"'));
    assert.ok(pages.length > 0, 'a run page shows Release v1.4.2');
  } finally {
    rmSync(tempRoot, { recursive: true, force: true });
  }
});

test('an untagged commit records no tag', async () => {
  const tempRoot = mkdtempSync(path.join(tmpdir(), 'vra-release-tag-'));
  try {
    const { caller } = taggedCheckout(tempRoot);
    git(caller, 'commit', '-q', '--allow-empty', '-m', 'second');
    const sha = git(caller, 'rev-parse', 'HEAD');
    const { collected } = await build(tempRoot, { sha, callerRoot: caller });
    for (const record of runRecords(collected)) {
      assert.equal(record.commit.sha, sha);
      assert.equal(Object.hasOwn(record.commit, 'tag'), false);
    }
  } finally {
    rmSync(tempRoot, { recursive: true, force: true });
  }
});

test('the site step no longer passes --git-dir to the reporter', () => {
  const source = readFileSync(path.join(repoRoot, 'src/site_action.py'), 'utf8');
  assert.equal(source.includes('--git-dir'), false);
});

test('the fixture and collect steps and the root action name the caller checkout', () => {
  const report = readFileSync(path.join(repoRoot, '.github/workflows/report.yml'), 'utf8');
  const named = report.match(/INPUT_CALLER_ROOT: \$\{\{ github\.workspace \}\}\/caller\n/g) ?? [];
  assert.ok(named.length >= 3, 'fixture-run, evaluators_run and collect name the caller checkout');
  assert.equal((report.match(/fetch-tags: true/g) ?? []).length, 2, 'the fixture and collect checkouts fetch tags');
  const action = readFileSync(path.join(repoRoot, 'action.yml'), 'utf8');
  assert.match(action, /INPUT_CALLER_ROOT: \$\{\{ github\.workspace \}\}/);
});
