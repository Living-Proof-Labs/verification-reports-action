// SPDX-License-Identifier: Apache-2.0
// #127: each run.json records one top-level `ref`, the ref under test as given.
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { writePlan } from '../src/plan.mjs';
import { buildRunRecord } from '../src/report.mjs';

const CALLER = 'Living-Proof-Labs/verification-reports-action';
const SHA = '0123456789abcdef0123456789abcdef01234567';
const OTHER = 'fedcba9876543210fedcba9876543210fedcba98';
const REPO = fileURLToPath(new URL('..', import.meta.url));
const SUMMARY = { capability: 'walk-hallway', system: { id: 'mock/stock' }, grade: 'PASS' };

function env(overrides) {
  return {
    ...process.env,
    GITHUB_REPOSITORY: CALLER,
    GITHUB_SHA: SHA,
    GITHUB_RUN_ID: '42',
    VERIFICATION_CREATED: '2026-11-23T00:00:00Z',
    INPUT_DEFINITIONS: 'tests/fixtures/robot/verifications/*.toml',
    INPUT_VERSION: '',
    INPUT_REPOSITORY: '',
    INPUT_REF: '',
    WORKFLOW_REPOSITORY: CALLER,
    ...overrides,
  };
}

function client(tags = {}) {
  const asked = [];
  return {
    asked,
    async resolve() {
      throw new Error('fixture definitions resolve no pins');
    },
    async tagCommit(repository, tag) {
      asked.push([repository, tag]);
      return tags[tag] ?? null;
    },
  };
}

async function plan(ref, resolver) {
  const work = mkdtempSync(path.join(tmpdir(), 'vra-run-ref-'));
  try {
    return await writePlan(
      env({
        INPUT_REF: ref,
        INPUT_PLAN_PATH: path.join(work, 'plan.json'),
        GITHUB_OUTPUT: path.join(work, 'out.txt'),
      }),
      REPO,
      resolver
    );
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}

function records(planned) {
  return planned.plan.definitions.map((item) => ({
    verifier: buildRunRecord({
      item: { ...item, execution: 'capability-verifier' },
      configuration: 'stock',
      summary: SUMMARY,
      env: env({}),
      version: '',
    }),
    fixture: buildRunRecord({ item, configuration: 'stock', summary: SUMMARY, env: env({}), version: '' }),
  }));
}

test('a release tag that points at GITHUB_SHA is recorded as given', async () => {
  const resolver = client({ 'v1.2.3': SHA });
  const planned = await plan('v1.2.3', resolver);
  assert.deepEqual(resolver.asked, [[CALLER, 'v1.2.3']]);
  for (const { verifier } of records(planned)) {
    assert.equal(verifier.ref, 'v1.2.3');
    assert.equal(verifier.commit.sha, SHA);
    assert.equal(verifier.robot.commit, SHA);
    assert.equal(verifier.commit.tag, undefined);
  }
});

test('a release tag that does not point at GITHUB_SHA fails the run', async () => {
  await assert.rejects(plan('v1.2.3', client({ 'v1.2.3': OTHER })), (error) => {
    assert.match(error.message, /v1\.2\.3/);
    assert.match(error.message, new RegExp(OTHER));
    assert.match(error.message, new RegExp(SHA));
    return true;
  });
});

test('a release tag that does not exist fails the run', async () => {
  await assert.rejects(plan('v9.9.9', client()), /v9\.9\.9/);
});

test('an empty ref records the commit under test, with no lookup', async () => {
  const resolver = client();
  const planned = await plan('', resolver);
  assert.deepEqual(resolver.asked, []);
  for (const { verifier } of records(planned)) assert.equal(verifier.ref, SHA);
});

test('the fixture run always records its commit, even when given a tag', async () => {
  const planned = await plan('v1.2.3', client({ 'v1.2.3': SHA }));
  for (const { fixture } of records(planned)) assert.equal(fixture.ref, SHA);
});

test('a ref that is neither the commit nor a vX.Y.Z tag is still refused', async () => {
  for (const ref of ['main', '1.2.3', 'v1.2', 'v01.2.3', OTHER]) {
    await assert.rejects(plan(ref, client({ [ref]: SHA })), /not ref/, ref);
  }
});

test('another repository stays pinned by a full commit SHA', async () => {
  const work = mkdtempSync(path.join(tmpdir(), 'vra-run-ref-'));
  try {
    await assert.rejects(
      writePlan(
        env({
          INPUT_REPOSITORY: 'Living-Proof-Labs/livingproof-unitree-g1',
          INPUT_REF: 'v1.2.3',
          INPUT_PLAN_PATH: path.join(work, 'plan.json'),
          GITHUB_OUTPUT: path.join(work, 'out.txt'),
        }),
        REPO,
        client({ 'v1.2.3': SHA })
      ),
      /full commit SHA/
    );
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
});
