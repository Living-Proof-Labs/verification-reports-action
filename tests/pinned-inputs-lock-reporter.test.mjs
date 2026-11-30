// SPDX-License-Identifier: Apache-2.0
// #129 review: in a real run, report.json, report.md and report.txt come from the lock's
// reporter image (the trial workflow's reporter-image). report.html must be re-rendered
// with Pinned inputs by that same image, never by the reporter this Action installs.
// Neither file records the reporter version, so the test pins the image identity: the
// page is drawn by the exact reporter-image string the plan hands the trial workflow.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { chmodSync, cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { resolvedTrialInputs } from '../src/provenance.mjs';
import { reportFiles } from './report-files.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const REPORTER = path.join(ROOT, '.venv/bin/livingproof-capability-report');
const SHA = '0123456789abcdef0123456789abcdef01234567';
const RECORDS = [
  {
    name: 'capability-verifier',
    repository: 'Living-Proof-Labs/capability-verifier',
    tag: 'v4.2.1',
    commit: SHA,
    digest: `sha256:${'a'.repeat(64)}`,
    status: 'verified',
  },
  {
    name: 'livingproof-capability-report',
    repository: 'Living-Proof-Labs/livingproof-capability-report',
    tag: 'v3.99.0',
    commit: SHA,
    digest: `sha256:${'b'.repeat(64)}`,
    status: 'verified',
  },
];

// A docker stand-in: logs its arguments, maps the -v mounts, and runs the reporter
// inside "the image" (here the repository's reporter) on the mapped paths.
function fakeDocker(bin, log) {
  const script = `#!${process.execPath}
const { appendFileSync } = require('node:fs');
const { execFileSync } = require('node:child_process');
const args = process.argv.slice(2);
appendFileSync(${JSON.stringify(log)}, JSON.stringify(args) + '\\n');
const mounts = [];
for (let i = 0; i < args.length; i++) {
  if (args[i] === '-v') mounts.push(args[i + 1].split(':'));
}
const image = args.findIndex((arg) => arg.startsWith('ghcr.io/'));
const mapped = args.slice(image + 1).map((arg) => {
  for (const [host, inside] of mounts) {
    if (arg === inside || arg.startsWith(inside + '/')) return host + arg.slice(inside.length);
  }
  return arg;
});
execFileSync(${JSON.stringify(REPORTER)}, mapped, { stdio: 'inherit' });
`;
  writeFileSync(path.join(bin, 'docker'), script);
  chmodSync(path.join(bin, 'docker'), 0o755);
}

// The Action's own reporter must not draw the page.
function refusingActionReporter(bin) {
  const script = `#!/bin/sh\necho "the Action's own reporter ran: $*" >&2\nexit 3\n`;
  writeFileSync(path.join(bin, 'livingproof-capability-report'), script);
  chmodSync(path.join(bin, 'livingproof-capability-report'), 0o755);
}

function sums(directory, names) {
  return `${names
    .map((name) => `${createHash('sha256').update(readFileSync(path.join(directory, name))).digest('hex')}  ${name}`)
    .join('\n')}\n`;
}

function assembleWithLockImage(work) {
  cpSync(path.join(ROOT, 'src'), path.join(work, 'src'), { recursive: true });
  const bin = path.join(work, 'bin');
  mkdirSync(bin);
  const log = path.join(work, 'docker.log');
  fakeDocker(bin, log);
  refusingActionReporter(bin);

  const files = reportFiles({
    capability: 'walk',
    grade: 'PASS',
    system: { id: 'g1' },
    k: 1,
    n: 1,
    required_passes: 1,
  });
  const artifact = path.join(work, 'downloaded/reports/vra-g1-capability-report-stock');
  mkdirSync(artifact, { recursive: true });
  const names = Object.keys(files).sort();
  for (const name of names) writeFileSync(path.join(artifact, name), files[name]);
  writeFileSync(path.join(artifact, 'SHA256SUMS'), sums(artifact, names));

  const item = {
    id: 'g1',
    path: 'verifications/g1.toml',
    execution: 'capability-verifier',
    configurations: ['stock'],
    artifactPrefix: 'vra-g1-',
    procedure: 'walk-hallway',
    robot: { repository: 'Example/robot', ref: SHA },
    callerRepository: 'Example/robot',
    provenance: RECORDS,
  };
  const out = path.join(work, 'out');
  const script = [
    `import { assembleVerifierDefinition } from ${JSON.stringify(path.join(work, 'src/assemble.mjs'))};`,
    `assembleVerifierDefinition(${JSON.stringify(item)}, ${JSON.stringify(path.join(work, 'downloaded'))}, ${JSON.stringify(out)}, { GITHUB_RUN_ID: '1', VERIFICATION_CREATED: '2026-11-30T00:00:00Z' }, '1.0.0');`,
  ].join('\n');
  execFileSync(process.execPath, ['--input-type=module', '-e', script], {
    env: { PATH: bin, HOME: work },
    stdio: 'pipe',
  });
  const calls = readFileSync(log, 'utf8').trim().split('\n').map((line) => JSON.parse(line));
  return { calls, files, directory: path.join(out, 'g1/stock') };
}

// The raw report.json view is the published report.json, which now carries inputs.
function withoutPinsAndRawJson(html) {
  return html
    .replace(/<div class='card'><section id="pinned-inputs">[\s\S]*?<\/section>\n<\/div>/, '')
    .replace(/(<details class='lossless'><summary>Full lossless report<\/summary><pre>)[\s\S]*?(<\/pre>)/, '$1$2');
}

test("report.html and report.json come from the same reporter: the lock's reporter-image", () => {
  const work = mkdtempSync(path.join(tmpdir(), 'vra-lock-reporter-'));
  try {
    const { calls, directory } = assembleWithLockImage(work);
    assert.equal(calls.length, 1, 'report.html is re-rendered once, in the lock reporter image');
    const [call] = calls;
    const image = call.find((arg) => arg.startsWith('ghcr.io/'));
    // The image the trial workflow got as reporter-image, which drew report.json.
    assert.equal(image, resolvedTrialInputs(RECORDS).reporter_image);
    assert.equal(image, `ghcr.io/living-proof-labs/livingproof-capability-report:3.99.0@sha256:${'b'.repeat(64)}`);
    const rest = call.slice(call.indexOf(image) + 1);
    assert.equal(rest[0], 'render');
    assert.ok(rest.includes('--pinned-inputs'));
    assert.deepEqual(rest.slice(rest.indexOf('--format'), rest.indexOf('--format') + 2), ['--format', 'html']);

    const report = JSON.parse(readFileSync(path.join(directory, 'report.json'), 'utf8'));
    assert.deepEqual(report.inputs, RECORDS);
    const html = readFileSync(path.join(directory, 'report.html'), 'utf8');
    assert.match(html, /<section id="pinned-inputs">[\s\S]*livingproof-capability-report: verified/);
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
});

test('the re-rendered page, minus Pinned inputs and the raw report.json view, is the page the reporter drew', () => {
  const work = mkdtempSync(path.join(tmpdir(), 'vra-lock-reporter-'));
  try {
    const { files, directory } = assembleWithLockImage(work);
    const before = files['report.html'];
    const after = readFileSync(path.join(directory, 'report.html'), 'utf8');
    assert.equal(before.includes('id="pinned-inputs"'), false);
    assert.notEqual(after, before);
    assert.equal(withoutPinsAndRawJson(after), withoutPinsAndRawJson(before));
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
});
