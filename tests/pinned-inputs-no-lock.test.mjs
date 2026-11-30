// SPDX-License-Identifier: Apache-2.0
// #129: in a real run whose lock resolved no pins, the collect job does not re-render
// report.html. The page stays byte for byte the one the reporter drew, no reporter image
// runs, and report.json gains an empty inputs list.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { installFakeDocker } from './fake-docker.mjs';
import { reportFiles } from './report-files.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const SHA = '0123456789abcdef0123456789abcdef01234567';

function sums(directory, names) {
  return `${names
    .map((name) => `${createHash('sha256').update(readFileSync(path.join(directory, name))).digest('hex')}  ${name}`)
    .join('\n')}\n`;
}

for (const [label, provenance] of [
  ['absent', undefined],
  ['empty', []],
]) {
  test(`a real run with ${label} lock pins keeps the reporter's report.html and runs no reporter image`, () => {
    const work = mkdtempSync(path.join(tmpdir(), 'vra-no-lock-'));
    try {
      cpSync(path.join(ROOT, 'src'), path.join(work, 'src'), { recursive: true });
      const bin = path.join(work, 'bin');
      const log = path.join(work, 'docker.log');
      installFakeDocker(bin, log);
      // Neither the Action's reporter nor any image may draw the page.
      writeFileSync(path.join(bin, 'livingproof-capability-report'), '#!/bin/sh\necho "reporter ran" >&2\nexit 3\n');
      chmodSync(path.join(bin, 'livingproof-capability-report'), 0o755);

      const files = reportFiles({ capability: 'walk', grade: 'PASS', system: { id: 'g1' }, k: 1, n: 1, required_passes: 1 });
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
        ...(provenance === undefined ? {} : { provenance }),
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

      const directory = path.join(out, 'g1/stock');
      assert.equal(existsSync(log), false, 'no reporter image ran');
      const html = readFileSync(path.join(directory, 'report.html'));
      assert.equal(Buffer.compare(html, Buffer.from(files['report.html'])), 0, 'report.html is the page the reporter drew');
      assert.equal(html.includes('id="pinned-inputs"'), false);
      assert.deepEqual(JSON.parse(readFileSync(path.join(directory, 'report.json'), 'utf8')).inputs, []);
      assert.deepEqual(JSON.parse(readFileSync(path.join(directory, 'run.json'), 'utf8')).inputs, []);
    } finally {
      rmSync(work, { recursive: true, force: true });
    }
  });
}
