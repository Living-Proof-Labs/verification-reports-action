// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';

const repoRoot = path.resolve(import.meta.dirname, '..');
const script = path.join(repoRoot, 'tools', 'use-image-reporter.sh');
const dockerfile = readFileSync(path.join(repoRoot, 'tools', 'image-reporter', 'Dockerfile'), 'utf8');
const image = dockerfile.match(/^FROM\s+(\S+)/m)?.[1];
const VERSION_LINE = 'livingproof-capability-report, version 5.0.12';

// A docker that records its calls and answers `run ... --version` as the image's Reporter does.
function sandbox() {
  const root = mkdtempSync(path.join(tmpdir(), 'vra-image-reporter-'));
  const bin = path.join(root, 'bin');
  mkdirSync(bin);
  mkdirSync(path.join(root, 'workspace'));
  mkdirSync(path.join(root, 'runner-temp'));
  writeFileSync(
    path.join(bin, 'docker'),
    `#!/usr/bin/env bash\necho "$*" >> "${root}/docker.log"\n[ "$1" = run ] && echo "${VERSION_LINE}"\nexit 0\n`
  );
  chmodSync(path.join(bin, 'docker'), 0o755);
  // A PATH of only what the script needs, so a Reporter installed on this machine is not found.
  for (const tool of ['bash', 'sed', 'head', 'mktemp', 'dirname', 'id', 'cat', 'chmod']) {
    const found = execFileSync('bash', ['-c', `command -v ${tool}`], { encoding: 'utf8' }).trim();
    symlinkSync(found, path.join(bin, tool));
  }
  const env = {
    PATH: bin,
    HOME: root,
    GITHUB_WORKSPACE: path.join(root, 'workspace'),
    RUNNER_TEMP: path.join(root, 'runner-temp'),
    GITHUB_PATH: path.join(root, 'github-path'),
    GITHUB_TOKEN: 'must-not-reach-the-container',
    GITHUB_RUN_ID: '77',
  };
  return { root, bin, env, log: () => readFileSync(path.join(root, 'docker.log'), 'utf8') };
}

test('without a Reporter on PATH the script puts a shim for the pinned image on GITHUB_PATH', () => {
  const box = sandbox();
  try {
    assert.ok(image, 'tools/image-reporter/Dockerfile names the livingproof image in its FROM line');
    const out = execFileSync('bash', [script], { env: box.env, encoding: 'utf8', cwd: box.env.GITHUB_WORKSPACE });
    assert.equal(out.trim(), VERSION_LINE);
    assert.match(box.log(), new RegExp(`^pull --quiet ${image.replaceAll('.', '\\.')}$`, 'm'));

    const shimDir = readFileSync(box.env.GITHUB_PATH, 'utf8').trim();
    assert.equal(path.dirname(shimDir), box.env.RUNNER_TEMP);
    const shown = execFileSync(path.join(shimDir, 'livingproof-capability-report'), ['render', 'run.json'], {
      env: { ...box.env, PATH: `${shimDir}:${box.env.PATH}` },
      cwd: box.env.GITHUB_WORKSPACE,
      encoding: 'utf8',
    });
    assert.equal(shown.trim(), VERSION_LINE);
    const run = box.log().trim().split('\n').filter((line) => line.startsWith('run ')).at(-1);
    assert.match(run, /--entrypoint livingproof-capability-report /);
    assert.ok(run.includes(` ${image} render run.json`), run);
    for (const dir of [box.env.GITHUB_WORKSPACE, box.env.RUNNER_TEMP]) {
      assert.ok(run.includes(`-v ${dir}:${dir}`), `${dir} is mounted at the same path`);
    }
    assert.ok(run.includes(`-w ${box.env.GITHUB_WORKSPACE}`));
    assert.match(run, /-e GITHUB_RUN_ID/);
    assert.doesNotMatch(run, /GITHUB_TOKEN|must-not-reach-the-container/);
  } finally {
    rmSync(box.root, { recursive: true, force: true });
  }
});

test('a job that already runs in the image keeps its own Reporter and pulls nothing', () => {
  const box = sandbox();
  try {
    const own = path.join(box.bin, 'livingproof-capability-report');
    writeFileSync(own, `#!/usr/bin/env bash\necho "${VERSION_LINE}"\n`);
    chmodSync(own, 0o755);
    const out = execFileSync('bash', [script], { env: box.env, encoding: 'utf8' });
    assert.equal(out.trim(), VERSION_LINE);
    assert.throws(() => box.log(), /ENOENT/, 'docker was not called');
  } finally {
    rmSync(box.root, { recursive: true, force: true });
  }
});
