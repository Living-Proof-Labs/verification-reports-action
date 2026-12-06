// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';

const repoRoot = path.resolve(import.meta.dirname, '..');
const script = path.join(repoRoot, 'tools', 'use-image-reporter.sh');
const dockerfile = readFileSync(path.join(repoRoot, 'tools', 'image-reporter', 'Dockerfile'), 'utf8');
const image = dockerfile.match(/^FROM\s+(\S+)/m)?.[1];
const VERSION_LINE = 'livingproof-capability-report, version 5.0.12';
// What `livingproof install --json` prints; the spacing shows the file is kept as written.
const INSTALLED_JSON = '{"installed": [{"name": "livingproof-capability-report", "version": "5.1.0"}]}';

// A docker that records its calls and answers `run ... --version` as the image's Reporter does.
function sandbox() {
  const root = mkdtempSync(path.join(tmpdir(), 'vra-image-reporter-'));
  const bin = path.join(root, 'bin');
  mkdirSync(bin);
  mkdirSync(path.join(root, 'workspace'));
  mkdirSync(path.join(root, 'runner-temp'));
  writeFileSync(
    path.join(bin, 'docker'),
    `#!/usr/bin/env bash
echo "$*" >> "${root}/docker.log"
{ printf '%s\\x1f' "$@"; echo; } >> "${root}/docker-args.log"
if [ "$1" = commit ]; then
  # Real docker commit has no --quiet; it exits 125 on a flag it does not know.
  for arg in "$@"; do
    case "$arg" in -*) if [ "$arg" != -a ] && [ "$arg" != -c ] && [ "$arg" != -m ] && [ "$arg" != -p ]; then echo "unknown flag: $arg" >&2; exit 125; fi ;; esac
  done
fi
if [ "$1" = run ]; then
  for arg in "$@"; do
    if [ "$arg" = install ]; then
      if [ -n "\${FAKE_INSTALL_REFUSES:-}" ]; then echo "\$FAKE_INSTALL_REFUSES" >&2; exit 1; fi
      printf '%s\\n' '${INSTALLED_JSON}'
      exit 0
    fi
  done
  echo "${VERSION_LINE}"
fi
exit 0
`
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
  return {
    root,
    bin,
    env,
    log: () => readFileSync(path.join(root, 'docker.log'), 'utf8'),
    // Each docker call as its argument list, so an argument is checked as it arrived.
    calls: () =>
      readFileSync(path.join(root, 'docker-args.log'), 'utf8')
        .split('\n')
        .filter(Boolean)
        .map((line) => line.split('\x1f').slice(0, -1)),
  };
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

const SPECS = 'livingproof-capability-report=5.1.0\n  other-package   third*=1.0\n';

test('with install empty nothing is installed and the shim runs the pinned image', () => {
  const box = sandbox();
  try {
    for (const empty of [undefined, '', ' \n ']) {
      const env = { ...box.env, GITHUB_OUTPUT: path.join(box.root, 'github-output') };
      if (empty !== undefined) env.INSTALL = empty;
      execFileSync('bash', [script], { env, encoding: 'utf8', cwd: box.env.GITHUB_WORKSPACE });
    }
    const verbs = box.calls().map((call) => call[0]);
    assert.deepEqual([...new Set(verbs)].sort(), ['pull', 'run']);
    assert.equal(box.calls().some((call) => call.includes('install')), false);
    const outputs = readFileSync(path.join(box.root, 'github-output'), 'utf8');
    assert.match(outputs, new RegExp(`^image=${image.replaceAll('.', '\\.')}$`, 'm'));
    assert.doesNotMatch(outputs, /install-json/, 'no install output, so run.json gets no install field');
  } finally {
    rmSync(box.root, { recursive: true, force: true });
  }
});

test('install specs reach livingproof install exactly as given and the shim runs the derived image', () => {
  const box = sandbox();
  try {
    // A file the glob in the spec could match: the specs must not be expanded.
    writeFileSync(path.join(box.env.GITHUB_WORKSPACE, 'third-x=1.0'), '');
    const env = { ...box.env, INSTALL: SPECS, GITHUB_OUTPUT: path.join(box.root, 'github-output') };
    execFileSync('bash', [script], { env, encoding: 'utf8', cwd: box.env.GITHUB_WORKSPACE });

    const calls = box.calls();
    const install = calls.find((call) => call[0] === 'run' && call.includes('install'));
    assert.ok(install, 'docker ran the install');
    const at = install.indexOf('install');
    assert.equal(install[at - 1], image, 'the install ran in the pinned image');
    assert.deepEqual(install.slice(at), ['install', '--json', 'livingproof-capability-report=5.1.0', 'other-package', 'third*=1.0']);
    const installJson = readFileSync(path.join(box.root, 'github-output'), 'utf8').match(/^install-json=(.+)$/m)?.[1];
    assert.ok(installJson, 'the step names the file holding the command output');
    assert.equal(readFileSync(installJson, 'utf8'), `${INSTALLED_JSON}\n`, 'the command output, byte for byte');

    const commit = calls.find((call) => call[0] === 'commit');
    assert.ok(commit, 'the result was committed to a local image');
    const derived = commit.at(-1);
    assert.notEqual(derived, image);
    assert.match(readFileSync(path.join(box.root, 'github-output'), 'utf8'), new RegExp(`^image=${derived}$`, 'm'));

    const shimDir = readFileSync(box.env.GITHUB_PATH, 'utf8').trim();
    execFileSync(path.join(shimDir, 'livingproof-capability-report'), ['render', 'run.json'], {
      env: { ...box.env, PATH: `${shimDir}:${box.env.PATH}` },
      cwd: box.env.GITHUB_WORKSPACE,
      encoding: 'utf8',
    });
    const render = box.calls().filter((call) => call[0] === 'run').at(-1);
    assert.ok(render.includes(derived), 'the shim runs the derived image');
    assert.equal(render.includes(image), false, 'not the pinned one');
    assert.ok(box.calls().some((call) => call[0] === 'rm'), 'the install container is removed');
  } finally {
    rmSync(box.root, { recursive: true, force: true });
  }
});

test('a spec livingproof install refuses fails the step with the command\'s own message', () => {
  const box = sandbox();
  try {
    const env = { ...box.env, INSTALL: 'a>=1.0', FAKE_INSTALL_REFUSES: 'a>=1.0: only NAME=VERSION or a bare name is supported' };
    assert.throws(
      () => execFileSync('bash', [script], { env, encoding: 'utf8', stdio: 'pipe', cwd: box.env.GITHUB_WORKSPACE }),
      (error) => error.status !== 0 && error.stderr.includes('only NAME=VERSION or a bare name is supported')
    );
    assert.equal(box.calls().some((call) => call[0] === 'commit'), false, 'nothing is committed');
    assert.equal(existsSync(box.env.GITHUB_PATH), false, 'no shim is put on PATH');
    assert.ok(box.calls().some((call) => call[0] === 'rm'), 'the install container is removed');
  } finally {
    rmSync(box.root, { recursive: true, force: true });
  }
});

test('a job already in the image installs in place, with the specs as given', () => {
  const box = sandbox();
  try {
    writeFileSync(path.join(box.env.GITHUB_WORKSPACE, 'third-x=1.0'), '');
    const log = path.join(box.root, 'livingproof.log');
    const own = path.join(box.bin, 'livingproof-capability-report');
    writeFileSync(own, `#!/usr/bin/env bash\necho "${VERSION_LINE}"\n`);
    writeFileSync(
      path.join(box.bin, 'livingproof'),
      `#!/usr/bin/env bash\n{ printf '%s\\x1f' "$@"; echo; } >> "${log}"\nprintf '%s\\n' '${INSTALLED_JSON}'\n`
    );
    for (const name of ['livingproof-capability-report', 'livingproof']) chmodSync(path.join(box.bin, name), 0o755);
    const githubOutput = path.join(box.root, 'github-output');
    execFileSync('bash', [script], {
      env: { ...box.env, INSTALL: SPECS, GITHUB_OUTPUT: githubOutput },
      encoding: 'utf8',
      cwd: box.env.GITHUB_WORKSPACE,
    });
    assert.equal(
      readFileSync(log, 'utf8'),
      'install\x1f--json\x1flivingproof-capability-report=5.1.0\x1fother-package\x1fthird*=1.0\x1f\n'
    );
    const installJson = readFileSync(githubOutput, 'utf8').match(/^install-json=(.+)$/m)?.[1];
    assert.equal(readFileSync(installJson, 'utf8'), `${INSTALLED_JSON}\n`);
    assert.throws(() => box.log(), /ENOENT/, 'docker was not called');
  } finally {
    rmSync(box.root, { recursive: true, force: true });
  }
});
