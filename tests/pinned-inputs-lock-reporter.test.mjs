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
import { installFakeDocker } from './fake-docker.mjs';
import { reportFiles } from './report-files.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const REPORTER = path.join(ROOT, '.venv/bin/livingproof-capability-report');
const BUNDLE = path.join(ROOT, 'tests/fixtures/robot/expected/fixture-hallway/stock/bundle.json');
const SHA = '0123456789abcdef0123456789abcdef01234567';
const RECORDS = [
  {
    name: 'capability-verifier',
    repository: 'Living-Proof-Labs/capability-verifier',
    tag: 'v4.2.13',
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

function assembleWithLockImage(work, drawn) {
  cpSync(path.join(ROOT, 'src'), path.join(work, 'src'), { recursive: true });
  const bin = path.join(work, 'bin');
  mkdirSync(bin);
  const log = path.join(work, 'docker.log');
  installFakeDocker(bin, log);
  refusingActionReporter(bin);

  const files =
    drawn ??
    reportFiles({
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

// The verifier's own Run Integrity result, as capability-verifier stores it in the bundle.
const RUN_INTEGRITY = {
  format: 'livingproof-evaluator-result/1.2.0',
  evaluator: { id: 'livingproof-run-integrity', kind: 'integrity', display_name: 'Run Integrity' },
  timestamps: { started_at: '2099-01-01T00:00:00Z', completed_at: '2099-01-01T00:00:00Z' },
  integrity: { run: { test_system_status: 'COMPLETED', success: true } },
};
// The line capability-verifier placed after the reporter drew the page (place_integrity_lines).
// capability-verifier#320 and verification-reports-action#135 stop writing and placing it.
const INTEGRITY_LINE = "<p class='stored-status integrity-status'>Run Integrity: can be trusted</p>";

/** The reporter's own files for the fixture bundle carrying a Run Integrity result. */
function drawnWithRunIntegrity(work) {
  const scratch = path.join(work, 'drawn');
  mkdirSync(scratch, { recursive: true });
  const bundle = JSON.parse(readFileSync(BUNDLE, 'utf8'));
  bundle.assessment.integrity_results = { 'livingproof-run-integrity': RUN_INTEGRITY };
  const manifest = path.join(scratch, 'bundle.json');
  writeFileSync(manifest, JSON.stringify(bundle));
  const files = {};
  for (const [format, name] of [
    ['json', 'report.json'],
    ['markdown', 'report.md'],
    ['html', 'report.html'],
  ]) {
    execFileSync(REPORTER, ['render', manifest, '--format', format, '-o', path.join(scratch, name)]);
    files[name] = readFileSync(path.join(scratch, name), 'utf8');
  }
  files['report.txt'] = execFileSync(REPORTER, ['render', path.join(scratch, 'report.json')], { encoding: 'utf8' });
  return files;
}

test('a run with a Run Integrity result: no integrity line on either page, and the pages match', () => {
  const work = mkdtempSync(path.join(tmpdir(), 'vra-lock-reporter-'));
  try {
    const drawn = drawnWithRunIntegrity(work);
    assert.match(drawn['report.html'], /livingproof-run-integrity/, 'the reporter drew the Run Integrity card');
    const { directory } = assembleWithLockImage(work, drawn);
    const before = drawn['report.html'];
    const after = readFileSync(path.join(directory, 'report.html'), 'utf8');
    assert.equal(before.includes('integrity-status'), false);
    assert.equal(after.includes('integrity-status'), false);
    assert.match(after, /livingproof-run-integrity/);
    assert.equal(withoutPinsAndRawJson(after), withoutPinsAndRawJson(before));
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
});

test("a page carrying the verifier's integrity line: the Action does not carry the line forward", () => {
  const work = mkdtempSync(path.join(tmpdir(), 'vra-lock-reporter-'));
  try {
    const drawn = drawnWithRunIntegrity(work);
    const clean = drawn['report.html'];
    // The reporter no longer draws the stored-status paragraph the verifier used to place its line
    // after, so the line goes at the top of the page's main section.
    const anchor = /<main class='wrap'>/;
    assert.match(clean, anchor);
    const carrying = clean.replace(anchor, (found) => `${found}${INTEGRITY_LINE}`);
    assert.notEqual(carrying, clean);
    const { directory } = assembleWithLockImage(work, { ...drawn, 'report.html': carrying });
    const after = readFileSync(path.join(directory, 'report.html'), 'utf8');
    assert.equal(after.includes('integrity-status'), false);
    // With the verifier's line gone from the evaluated page too, the two pages are identical.
    assert.equal(withoutPinsAndRawJson(after), withoutPinsAndRawJson(carrying.replace(INTEGRITY_LINE, '')));
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
});
