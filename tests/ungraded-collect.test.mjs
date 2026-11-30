// SPDX-License-Identifier: Apache-2.0
// #143: the Action needs no grade and writes no run outcome of its own. The collect job
// takes a ready-made report.json that declares no run summary, or a summary with no
// grade, publishes the run, and records no outcome or grade anywhere.
import assert from 'node:assert/strict';
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { collectReports } from '../src/collect.mjs';
import { REQUIRED_INPUTS } from '../src/provenance.mjs';
import { writeChecksums } from '../src/report.mjs';

const CALLER = 'Example/caller';
const SHA = '0123456789abcdef0123456789abcdef01234567';

// The lock's reporter image re-renders report.html with Pinned inputs. That render is the
// reporter's job, not this one's: this stand-in writes the stored page back unchanged.
function installCopyDocker(bin) {
  mkdirSync(bin, { recursive: true });
  const script = `#!${process.execPath}
const { copyFileSync } = require('node:fs');
const args = process.argv.slice(2);
const mounts = {};
for (let i = 0; i < args.length; i++) {
  if (args[i] === '-v') {
    const [host, inside] = args[i + 1].split(':');
    mounts[inside] = host;
  }
}
copyFileSync(mounts['/report'] + '/report.html', mounts['/out'] + '/report.html');
`;
  writeFileSync(path.join(bin, 'docker'), script);
  chmodSync(path.join(bin, 'docker'), 0o755);
}

const REPORTS = {
  'no run summary': { report_version: '1.0.0', inputs: [] },
  'an empty run summary list': { report_version: '1.0.0', summaries: [], inputs: [] },
  'a run summary with no grade': {
    report_version: '1.0.0',
    summaries: [{ capability: 'walk', system: { id: 'robot/stock' }, k: null, n: 1 }],
    inputs: [],
  },
};

for (const [name, report] of Object.entries(REPORTS)) {
  test(`collect publishes a run whose report.json has ${name}, and writes no outcome or grade`, () => {
    const tempRoot = mkdtempSync(path.join(tmpdir(), 'vra-ungraded-'));
    const savedPath = process.env.PATH;
    try {
      const item = {
        id: 'walk',
        path: 'verifications/walk.toml',
        procedure: 'scenario',
        configurations: ['stock'],
        execution: 'capability-verifier',
        robot: { repository: 'Example/robot', ref: SHA },
        callerRepository: CALLER,
        artifactPrefix: 'vra-walk-',
        provenance: REQUIRED_INPUTS.map((input) => ({
          name: input,
          repository: `Example/${input}`,
          tag: 'v1.0.0',
          commit: SHA,
          digest: `sha256:${'ab'.repeat(32)}`,
          status: 'resolved',
          result: 'resolved',
          attestation: 'not-published',
          checks: { release: 'passed', commit: 'resolved', digest: 'resolved', attestation: 'not-published' },
        })),
        lock: { robot: { commit: SHA } },
      };
      const reportDir = path.join(tempRoot, 'downloaded', 'reports', 'vra-walk-capability-report-stock');
      mkdirSync(reportDir, { recursive: true });
      writeFileSync(path.join(reportDir, 'report.json'), `${JSON.stringify(report)}\n`);
      writeFileSync(path.join(reportDir, 'report.md'), '# walk\n');
      writeFileSync(path.join(reportDir, 'report.txt'), 'walk\n');
      writeFileSync(path.join(reportDir, 'report.html'), '<!doctype html><title>walk</title>\n');
      writeChecksums(reportDir);
      const planPath = path.join(tempRoot, 'plan.json');
      writeFileSync(planPath, `${JSON.stringify({ definitions: [item] })}\n`);
      const outputDir = path.join(tempRoot, 'out');
      const githubOutput = path.join(tempRoot, 'github-output.txt');
      installCopyDocker(path.join(tempRoot, 'bin'));
      process.env.PATH = `${path.join(tempRoot, 'bin')}${path.delimiter}${savedPath ?? ''}`;

      const collected = collectReports(
        {
          ...process.env,
          GITHUB_REPOSITORY: CALLER,
          GITHUB_SHA: SHA,
          GITHUB_RUN_ID: '7',
          VERIFICATION_CREATED: '2026-12-01T00:00:00Z',
          INPUT_PLAN_PATH: planPath,
          INPUT_OUTPUT_DIR: outputDir,
          INPUT_FIXTURE_ROOT: path.join(tempRoot, 'no-fixture'),
          INPUT_VERIFIER_ROOT: path.join(tempRoot, 'downloaded'),
          INPUT_VERSION: '1.2.3',
          GITHUB_OUTPUT: githubOutput,
        },
        tempRoot
      );

      assert.equal(collected.outputs.status, 'ok');
      assert.deepEqual(Object.keys(collected.outputs).sort(), ['report-path', 'status']);
      const written = readFileSync(githubOutput, 'utf8');
      assert.match(written, /^status=ok$/m);
      assert.doesNotMatch(written, /^grades?[=<]/m);
      const directory = path.join(outputDir, 'walk', 'stock');
      const run = JSON.parse(readFileSync(path.join(directory, 'run.json'), 'utf8'));
      assert.equal(Object.hasOwn(run, 'outcome'), false);
      assert.equal(run.robot.commit, SHA);
      const published = JSON.parse(readFileSync(path.join(directory, 'report.json'), 'utf8'));
      assert.deepEqual(published.summaries, report.summaries);
    } finally {
      process.env.PATH = savedPath;
      rmSync(tempRoot, { recursive: true, force: true });
    }
  });
}
