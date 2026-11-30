// SPDX-License-Identifier: Apache-2.0
// #129: report.html gets its Pinned inputs section from the reporter's own
// `render --pinned-inputs` command. The Action imports no reporter Python package.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const REPORTER = path.join(ROOT, '.venv/bin/livingproof-capability-report');
const BUNDLE = path.join(ROOT, 'tests/fixtures/robot/expected/fixture-hallway/stock/bundle.json');
const PINS = [
  { name: 'livingproof-capability-report', status: 'verified' },
  { name: 'livingproof-sim-mujoco', status: 'fixture' },
];

test('report.html has the Pinned inputs section with no reporter Python package importable by the Action', () => {
  const work = mkdtempSync(path.join(tmpdir(), 'vra-pins-render-'));
  try {
    // A copy of src/ with no .venv beside it, and only the reporter command on PATH.
    cpSync(path.join(ROOT, 'src'), path.join(work, 'src'), { recursive: true });
    const bin = path.join(work, 'bin');
    mkdirSync(bin);
    symlinkSync(REPORTER, path.join(bin, 'livingproof-capability-report'));
    const reports = path.join(work, 'reports');
    mkdirSync(reports);
    for (const [format, name] of [
      ['json', 'report.json'],
      ['markdown', 'report.md'],
      ['html', 'report.html'],
    ]) {
      execFileSync(REPORTER, ['render', BUNDLE, '--format', format, '-o', path.join(reports, name)]);
    }
    execFileSync('cp', [path.join(reports, 'report.md'), path.join(reports, 'report.txt')]);
    assert.equal(readFileSync(path.join(reports, 'report.html'), 'utf8').includes('id="pinned-inputs"'), false);

    const out = path.join(work, 'out');
    const script = [
      `import { readFileSync } from 'node:fs';`,
      `import { writeConfiguration } from ${JSON.stringify(path.join(work, 'src/report.mjs'))};`,
      `const files = {};`,
      `for (const name of ['report.html', 'report.md', 'report.json', 'report.txt']) {`,
      `  files[name] = readFileSync(${JSON.stringify(reports)} + '/' + name, 'utf8');`,
      `}`,
      `writeConfiguration(${JSON.stringify(out)}, { files, evidence: null, runRecord: { inputs: ${JSON.stringify(PINS)} } });`,
    ].join('\n');
    execFileSync(process.execPath, ['--input-type=module', '-e', script], {
      env: { PATH: bin, HOME: work },
      stdio: 'pipe',
    });
    assert.equal(existsSync(path.join(work, '.venv')), false);
    const html = readFileSync(path.join(out, 'report.html'), 'utf8');
    const section = html.match(/<section id="pinned-inputs">[\s\S]*?<\/section>/);
    assert.ok(section, 'report.html has no Pinned inputs section');
    assert.match(section[0], /livingproof-capability-report/);
    assert.match(section[0], /livingproof-sim-mujoco/);
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
});
