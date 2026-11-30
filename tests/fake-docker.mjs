// SPDX-License-Identifier: Apache-2.0
// Test helper: a `docker` stand-in for the collect job's lock-reporter re-render (#129).
// It logs its arguments, maps the -v mounts, and runs the repository's reporter as
// "the image". Tests check the image ref it was given; no container runs.
import { chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const REPORTER = path.join(ROOT, '.venv/bin/livingproof-capability-report');

export function installFakeDocker(bin, log) {
  mkdirSync(bin, { recursive: true });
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

/** Run fn with the stand-in first on this process's PATH. */
export function withFakeDocker(fn) {
  const work = mkdtempSync(path.join(tmpdir(), 'vra-fake-docker-'));
  const saved = process.env.PATH;
  try {
    installFakeDocker(path.join(work, 'bin'), path.join(work, 'docker.log'));
    process.env.PATH = `${path.join(work, 'bin')}${path.delimiter}${saved ?? ''}`;
    return fn();
  } finally {
    process.env.PATH = saved;
    rmSync(work, { recursive: true, force: true });
  }
}
