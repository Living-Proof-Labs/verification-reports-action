// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { chmodSync, existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';

const script = path.resolve(import.meta.dirname, '..', 'tools', 'layer-image-packages.sh');

function purelib(venv) {
  return execFileSync(path.join(venv, 'bin', 'python'), ['-c', 'import sysconfig; print(sysconfig.get_paths()["purelib"])'], {
    encoding: 'utf8',
  }).trim();
}

function makeVenv(dir) {
  execFileSync('python3', ['-m', 'venv', '--without-pip', dir]);
  return purelib(dir);
}

// A stand-in for the image's /opt/livingproof: the two packages, their metadata and the
// Reporter command, in a venv that is not the dev environment.
function fakeImage(root) {
  const image = path.join(root, 'image');
  const site = makeVenv(image);
  for (const [module, name, version] of [
    ['livingproof_capability_report', 'livingproof-capability-report', '9.9.9'],
    ['livingproof_common', 'livingproof-common', '8.8.8'],
  ]) {
    mkdirSync(path.join(site, module));
    writeFileSync(path.join(site, module, '__init__.py'), `WHERE = ${JSON.stringify(image)}\n`);
    const info = path.join(site, `${module}-${version}.dist-info`);
    mkdirSync(info);
    writeFileSync(path.join(info, 'METADATA'), `Metadata-Version: 2.1\nName: ${name}\nVersion: ${version}\n`);
  }
  const command = path.join(image, 'bin', 'livingproof-capability-report');
  writeFileSync(command, '#!/bin/sh\necho "livingproof-capability-report, version 9.9.9"\n');
  chmodSync(command, 0o755);
  return image;
}

function run(env) {
  return spawnSync('bash', [script], { env: { PATH: process.env.PATH, HOME: process.env.HOME, ...env }, encoding: 'utf8' });
}

test('the dev environment imports the image\'s Reporter and Common and finds its Reporter command', () => {
  const root = mkdtempSync(path.join(tmpdir(), 'vra-layer-'));
  try {
    const image = fakeImage(root);
    const dev = path.join(root, 'dev');
    makeVenv(dev);
    const before = spawnSync(path.join(dev, 'bin', 'python'), ['-c', 'import livingproof_capability_report']);
    assert.notEqual(before.status, 0, 'the dev environment starts without the Reporter');

    const result = run({ LIVINGPROOF_IMAGE_VENV: image, UV_PROJECT_ENVIRONMENT: dev });
    assert.equal(result.status, 0, result.stderr);
    assert.match(result.stdout, /Reporter 9\.9\.9, Common 8\.8\.8/, 'the run prints what it found');

    const where = execFileSync(path.join(dev, 'bin', 'python'), ['-c', 'import livingproof_common as c; print(c.WHERE)'], {
      encoding: 'utf8',
    }).trim();
    assert.equal(where, image, 'Common comes from the image');
    const command = path.join(dev, 'bin', 'livingproof-capability-report');
    assert.ok(existsSync(command));
    assert.match(execFileSync(command, ['--version'], { encoding: 'utf8' }), /version 9\.9\.9/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('without the image\'s Reporter the script fails and says where to run', () => {
  const root = mkdtempSync(path.join(tmpdir(), 'vra-layer-'));
  try {
    const dev = path.join(root, 'dev');
    makeVenv(dev);
    const result = run({ LIVINGPROOF_IMAGE_VENV: path.join(root, 'absent'), UV_PROJECT_ENVIRONMENT: dev });
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /livingproof image/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
