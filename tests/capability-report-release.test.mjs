// SPDX-License-Identifier: Apache-2.0
// #118: the capability-report-release input. The value is the reporter's package
// version without a v. Every reporter install, default or override, is
// `livingproof plugins install livingproof-capability-report --version <value>`.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import test from 'node:test';
import * as report from '../src/report.mjs';

const read = (file) => readFileSync(new URL(`../${file}`, import.meta.url), 'utf8');
const INSTALLER = 'tools/install-reporter.sh';
const TESTED = read('pyproject.toml').match(/"livingproof-capability-report==(\d+\.\d+\.\d+)"/)[1];

function inputDefault(text, file) {
  const block = text.match(/\n {4,6}capability-report-release:\n((?: {6,8}.*\n)+)/);
  assert.ok(block, `${file} declares capability-report-release`);
  const value = block[1].match(/default: '([^']*)'/);
  assert.ok(value, `${file} gives capability-report-release a quoted default`);
  return value[1];
}

test('report.yml, action.yml and site/action.yml default to the tested reporter version', () => {
  for (const file of ['.github/workflows/report.yml', 'action.yml', 'site/action.yml']) {
    assert.equal(inputDefault(read(file), file), TESTED, file);
  }
  assert.match(TESTED, /^\d+\.\d+\.\d+$/);
});

test('every reporter install is the livingproof installer with the input', () => {
  const installer = read(INSTALLER);
  assert.match(
    installer,
    /livingproof" plugins install livingproof-capability-report --version "\$version"/
  );
  const calls = {
    '.github/workflows/report.yml': 2,
    'action.yml': 1,
    'site/action.yml': 1,
  };
  for (const [file, count] of Object.entries(calls)) {
    const text = read(file);
    const found = text.match(/tools\/install-reporter\.sh"? "\$\{\{ inputs\.capability-report-release \}\}"/g) ?? [];
    assert.equal(found.length, count, `${file} installs the reporter ${count} time(s) from the input`);
    assert.doesNotMatch(text, /install-pinned-reporter|requirements\.txt|--require-hashes/, file);
  }
  assert.match(read('.github/workflows/report.yml'), /install-reporter\.sh" --check "\$\{\{ inputs\.capability-report-release \}\}"/);
  for (const gone of ['tools/install-pinned-reporter.sh', 'site/requirements.in', 'site/requirements.txt']) {
    assert.equal(existsSync(new URL(`../${gone}`, import.meta.url)), false, `${gone} is removed`);
  }
});

function check(value) {
  return spawnSync('bash', [INSTALLER, '--check', value], {
    cwd: new URL('..', import.meta.url),
    encoding: 'utf8',
  });
}

test('the installer takes a package version and refuses a leading v or any other form', () => {
  assert.equal(check('3.27.10').status, 0);
  const prefixed = check('v3.27.10');
  assert.notEqual(prefixed.status, 0);
  assert.match(prefixed.stderr, /package version such as 3\.27\.10/);
  assert.match(prefixed.stderr, /leading v/);
  for (const value of ['', '3.27', '3.27.10.1', 'latest', '03.27.10', '3.27.10 ', '3.27.10\n']) {
    const result = check(value);
    assert.notEqual(result.status, 0, JSON.stringify(value));
    assert.match(result.stderr, /package version such as 3\.27\.10/, JSON.stringify(value));
  }
});

function record(env) {
  const item = { robot: { repository: 'o/r', ref: 'a'.repeat(40) }, id: 'v', path: 'v.toml', provenance: [{ name: 'capability-verifier', status: 'verified' }] };
  const summary = { capability: 'c', system: { id: 's' }, grade: 'PASS', k: 1, n: 1 };
  return report.buildRunRecord({ item, configuration: 'stock', summary, env, version: '' });
}

test('run.json and the report record the reporter version installed', () => {
  const run = record({ CAPABILITY_REPORT_RELEASE: '3.27.9' });
  assert.equal(run.capability_report_release, '3.27.9');
  assert.deepEqual(run.inputs, [{ name: 'capability-verifier', status: 'verified' }]);
  assert.equal(typeof report.stampedInputs, 'function');
  const text = report.pinnedInputsText(report.stampedInputs(run));
  assert.match(text, /^capability-verifier: verified \(attestation matched\)$/m);
  assert.match(text, /^livingproof-capability-report 3\.27\.9: installed$/m);
});
