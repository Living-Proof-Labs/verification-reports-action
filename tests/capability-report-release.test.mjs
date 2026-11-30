// SPDX-License-Identifier: Apache-2.0
// #118: the capability-report-release input. The value is the reporter's package
// version without a v. The reporter runs from its published image,
// ghcr.io/living-proof-labs/livingproof-capability-report:<version>, pinned by the
// digest the release publishes, for the default and for an override.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { chmodSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import * as report from '../src/report.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const read = (file) => readFileSync(path.join(ROOT, file), 'utf8');
const IMAGE = 'ghcr.io/living-proof-labs/livingproof-capability-report';
const WRAPPER = 'tools/in-capability-report-image.sh';

async function resolver() {
  return import('../src/capability-report-image.mjs');
}

function inputDefault(text, file) {
  const block = text.match(/\n {4,6}capability-report-release:\n((?: {6,8}.*\n)+)/);
  assert.ok(block, `${file} declares capability-report-release`);
  const value = block[1].match(/default: '([^']*)'/);
  assert.ok(value, `${file} gives capability-report-release a quoted default`);
  return value[1];
}

test('report.yml, action.yml and site/action.yml default to the tested reporter version', async () => {
  const { TESTED } = await resolver();
  assert.match(TESTED.version, /^\d+\.\d+\.\d+$/);
  assert.match(TESTED.digest, /^sha256:[0-9a-f]{64}$/);
  for (const file of ['.github/workflows/report.yml', 'action.yml', 'site/action.yml']) {
    assert.equal(inputDefault(read(file), file), TESTED.version, file);
  }
});

test('every place the reporter ran from an install now resolves the published image', () => {
  const resolves = {
    '.github/workflows/report.yml': 2,
    'action.yml': 1,
    'site/action.yml': 1,
  };
  for (const [file, count] of Object.entries(resolves)) {
    const text = read(file);
    const calls = text.match(/node "[^"\n]*src\/capability-report-image\.mjs"/g) ?? [];
    assert.equal(calls.length, count, `${file} resolves the reporter image ${count} time(s)`);
    const env = text.match(/INPUT_CAPABILITY_REPORT_RELEASE: \$\{\{ inputs\.capability-report-release \}\}/g) ?? [];
    assert.equal(env.length, count, `${file} passes the input to each resolve`);
    assert.doesNotMatch(text, /install-pinned-reporter|requirements\.txt|--require-hashes|plugins install|-reporting/, file);
  }
  assert.match(
    read('site/action.yml'),
    /run: bash "\$SITE_ACTION_PATH\/\.\.\/tools\/in-capability-report-image\.sh" --python "\$SITE_ACTION_PATH\/\.\.\/src\/site_action\.py"/
  );
  assert.doesNotMatch(read('.github/workflows/verify.yml'), /install-pinned-reporter|requirements\.txt/);
  for (const gone of ['tools/install-pinned-reporter.sh', 'site/requirements.in', 'site/requirements.txt']) {
    assert.equal(existsSync(path.join(ROOT, gone)), false, `${gone} is removed`);
  }
});

test('the value is a package version; a leading v or any other form is refused', async () => {
  const { checkRelease } = await resolver();
  assert.equal(checkRelease('3.27.10'), '3.27.10');
  assert.throws(() => checkRelease('v3.27.10'), /package version such as 3\.27\.10, found "v3\.27\.10"\. Give it without the leading v\./);
  for (const value of ['', '3.27', '3.27.10.1', 'latest', '03.27.10', '3.27.10 ', '3.27.10\n', undefined]) {
    assert.throws(() => checkRelease(value), /capability-report-release must be a package version such as 3\.27\.10/, JSON.stringify(value));
  }
});

test('the image is the release-published digest, matched against the registry', async () => {
  const { checkedImage, TESTED } = await resolver();
  const digest = `sha256:${'a'.repeat(64)}`;
  const found = { releaseFound: true, publishedDigest: digest, imageDigest: digest };
  assert.deepEqual(checkedImage('3.27.8', found), { version: '3.27.8', digest, image: `${IMAGE}:3.27.8@${digest}` });
  assert.throws(() => checkedImage('3.27.8', { releaseFound: false }), /no release v3\.27\.8/);
  assert.throws(() => checkedImage('3.27.8', { ...found, publishedDigest: null }), /publishes no image digest/);
  assert.throws(
    () => checkedImage('3.27.8', { ...found, imageDigest: `sha256:${'b'.repeat(64)}` }),
    /registry digest .* differs from the digest the release publishes/
  );
  assert.throws(
    () => checkedImage(TESTED.version, found),
    /differs from the tested digest/
  );
  const tested = { releaseFound: true, publishedDigest: TESTED.digest, imageDigest: TESTED.digest };
  assert.equal(checkedImage(TESTED.version, tested).image, `${IMAGE}:${TESTED.version}@${TESTED.digest}`);
});

function fakeDocker() {
  const dir = mkdtempSync(path.join(tmpdir(), 'vra-docker-'));
  const docker = path.join(dir, 'docker');
  writeFileSync(docker, '#!/usr/bin/env bash\nprintf "%s\\n" "$@"\n');
  chmodSync(docker, 0o755);
  return dir;
}

test('the wrapper runs a command in the digest-pinned image as this user', () => {
  const bin = fakeDocker();
  const image = `${IMAGE}:3.27.8@sha256:${'a'.repeat(64)}`;
  const run = (env, args) =>
    spawnSync('bash', [WRAPPER, ...args], {
      cwd: ROOT,
      encoding: 'utf8',
      env: { PATH: `${bin}:${process.env.PATH}`, ...env },
    });
  const ok = run({ CAPABILITY_REPORT_IMAGE: image, INPUT_RUNS_DIR: 'runs' }, ['--python', 'src/site_action.py']);
  assert.equal(ok.status, 0, ok.stderr);
  const args = ok.stdout.trim().split('\n');
  assert.deepEqual(args.slice(0, 2), ['run', '--rm']);
  assert.ok(args.includes('--entrypoint') && args[args.indexOf('--entrypoint') + 1] === 'python');
  assert.equal(args[args.indexOf('--user') + 1], `${process.getuid()}:${process.getgid()}`);
  assert.ok(args.includes(`${ROOT.replace(/\/$/, '')}:${ROOT.replace(/\/$/, '')}`));
  assert.equal(args[args.indexOf('-w') + 1], ROOT.replace(/\/$/, ''));
  assert.ok(args.includes('INPUT_RUNS_DIR'));
  assert.deepEqual(args.slice(-2), [image, 'src/site_action.py']);
  const missing = run({}, ['--version']);
  assert.notEqual(missing.status, 0);
  assert.match(missing.stderr, /CAPABILITY_REPORT_IMAGE/);
  const unpinned = run({ CAPABILITY_REPORT_IMAGE: `${IMAGE}:3.27.8` }, ['--version']);
  assert.notEqual(unpinned.status, 0);
  assert.match(unpinned.stderr, /digest-pinned/);
});

test('report.html is stamped inside the image when the Action resolved one', () => {
  assert.equal(typeof report.reporterPython, 'function');
  const image = `${IMAGE}:3.27.8@sha256:${'a'.repeat(64)}`;
  assert.deepEqual(report.reporterPython({ CAPABILITY_REPORT_IMAGE: image }), [
    'bash',
    [path.join(ROOT, WRAPPER), '--python'],
  ]);
});

function record(env) {
  const item = { robot: { repository: 'o/r', ref: 'a'.repeat(40) }, id: 'v', path: 'v.toml', provenance: [{ name: 'capability-verifier', status: 'verified' }] };
  const summary = { capability: 'c', system: { id: 's' }, grade: 'PASS', k: 1, n: 1 };
  return report.buildRunRecord({ item, configuration: 'stock', summary, env, version: '' });
}

test('run.json and the report record the reporter version installed', () => {
  const run = record({ CAPABILITY_REPORT_RELEASE: '3.27.8' });
  assert.equal(run.capability_report_release, '3.27.8');
  assert.deepEqual(run.inputs, [{ name: 'capability-verifier', status: 'verified' }]);
  assert.equal(typeof report.stampedInputs, 'function');
  const text = report.pinnedInputsText(report.stampedInputs(run));
  assert.match(text, /^capability-verifier: verified \(attestation matched\)$/m);
  assert.match(text, /^livingproof-capability-report 3\.27\.8: installed$/m);
});
