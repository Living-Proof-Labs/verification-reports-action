// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import test from 'node:test';
import { validateSharedRuntimeContract } from '../src/shared-runtime-contract.mjs';

const digest = (character) => `sha256:${character.repeat(64)}`;
const sha = (character) => character.repeat(40);
const image = 'ghcr.io/living-proof-labs/livingproof';

// Synthetic identity, distribution, and execution evidence for equality tests only.
// No released Living Proof image is claimed to contain or execute this Verifier wheel.
function contract(distribution = 'capability-verifier') {
  const source = {
    repository: 'Living-Proof-Labs/capability-verifier',
    tag: 'v4.2.13',
    sourceSha: sha('d'),
  };
  const wheel = {
    registry: 'pypi.org',
    name: distribution,
    version: '4.2.12',
    digest: digest('e'),
    source,
  };
  const runtimeRelease = {
    repository: 'Living-Proof-Labs/livingproof',
    tag: 'v2.2.24',
    immutable: true,
    sourceSha: sha('f'),
    imageRef: `${image}:2.2.24@${digest('a')}`,
    indexDigest: digest('a'),
    platforms: [
      { os: 'linux', architecture: 'amd64', manifestDigest: digest('b'), configDigest: digest('c') },
      { os: 'linux', architecture: 'arm64', manifestDigest: digest('1'), configDigest: digest('2') },
    ],
  };
  return {
    expected: {
      runtimeImageRef: runtimeRelease.imageRef,
      runtimeSourceSha: runtimeRelease.sourceSha,
      verifierTag: source.tag,
      verifierSourceSha: source.sourceSha,
      verifierVersion: wheel.version,
      verifierWheelDigest: wheel.digest,
    },
    runtimeRelease,
    verifierRelease: { ...source, immutable: true, wheel },
    observations: runtimeRelease.platforms.map((platform) => ({
      ...platform,
      executed: true,
      imageRef: runtimeRelease.imageRef,
      indexDigest: runtimeRelease.indexDigest,
      installedVerifier: {
        name: wheel.name,
        version: wheel.version,
        wheelDigest: wheel.digest,
        source: { ...source },
        verifyEntry: {
          group: 'livingproof.capability.commands',
          name: 'verify',
          value: 'capability_verifier.plugin:verify',
          owner: distribution,
          modulePath: '/opt/livingproof/lib/python3.12/site-packages/capability_verifier/plugin.py',
        },
      },
    })),
  };
}

test('binds both native executions to separately locked and verified immutable releases', () => {
  const input = contract();
  input.observations.reverse();
  const before = structuredClone(input);
  assert.equal(validateSharedRuntimeContract(input), true);
  assert.deepEqual(input, before);
});

test('legacy locks still require the old distribution even when newer evidence agrees with itself', () => {
  const input = contract('livingproof-verifier');
  assert.throws(() => validateSharedRuntimeContract(input), /published capability-verifier wheel/);
});

test('the expected distribution must be a reviewed canonical name when present', () => {
  for (const value of [undefined, null, '', 0, [], 'verifier', 'LivingProof-Verifier',
    'livingproof_verifier', 'capability-verifier\n', 'https://pypi.org/project/livingproof-verifier/']) {
    const input = contract();
    input.expected.verifierDistribution = value;
    assert.throws(() => validateSharedRuntimeContract(input), /expected verifierDistribution must be/);
  }
});

for (const [name, other] of [
  ['capability-verifier', 'livingproof-verifier'],
  ['livingproof-verifier', 'capability-verifier'],
]) {
  test(`accepts only the explicitly locked ${name} distribution and owner`, () => {
    const valid = contract(name);
    valid.expected.verifierDistribution = name;
    assert.equal(validateSharedRuntimeContract(valid), true);

    // A wheel and both receipts can agree with one another and still disagree with the lock.
    const crossed = contract(other);
    crossed.expected.verifierDistribution = name;
    assert.throws(() => validateSharedRuntimeContract(crossed), /published .* wheel name/);

    const wrongInstall = structuredClone(valid);
    wrongInstall.observations[0].installedVerifier.name = other;
    assert.throws(() => validateSharedRuntimeContract(wrongInstall), /installed Verifier differs/);

    const wrongOwner = structuredClone(valid);
    wrongOwner.observations[1].installedVerifier.verifyEntry.owner = other;
    assert.throws(() => validateSharedRuntimeContract(wrongOwner), /verify entry point is not owned/);
  });
}

test('requires a normalized contract with a separate lock and release records', () => {
  assert.throws(() => validateSharedRuntimeContract(null), /input is missing/);
  const input = contract();
  delete input.expected;
  assert.throws(() => validateSharedRuntimeContract(input), /expected lock is missing/);
});

for (const [name, mutate, error] of [
  ['mutable runtime release', (x) => { x.runtimeRelease.immutable = false; }, /immutable release/],
  ['foreign runtime source', (x) => { x.runtimeRelease.repository = 'Elsewhere/livingproof'; }, /immutable release/],
  ['runtime source differs from lock', (x) => { x.runtimeRelease.sourceSha = sha('5'); }, /runtime image or source/],
  ['noncanonical runtime source hash', (x) => {
    x.expected.runtimeSourceSha += '\n';
    x.runtimeRelease.sourceSha += '\n';
  }, /immutable release/],
  ['non-version runtime tag', (x) => { x.runtimeRelease.tag = 'latest'; }, /immutable release/],
  ['tag-only runtime image', (x) => {
    x.expected.runtimeImageRef = x.runtimeRelease.imageRef = `${image}:2.2.24`;
  }, /runtime image or source/],
  ['development runtime image', (x) => {
    x.expected.runtimeImageRef = x.runtimeRelease.imageRef = `${image}:2.2.24-development@${digest('a')}`;
  }, /runtime image or source/],
  ['legacy Verifier runtime', (x) => {
    x.expected.runtimeImageRef = x.runtimeRelease.imageRef =
      `ghcr.io/living-proof-labs/capability-verifier-hallway:2.2.24@${digest('a')}`;
  }, /runtime image or source/],
  ['foreign runtime image', (x) => {
    x.expected.runtimeImageRef = x.runtimeRelease.imageRef =
      `ghcr.io/elsewhere/livingproof:2.2.24@${digest('a')}`;
  }, /runtime image or source/],
  ['malformed public index digest', (x) => { x.runtimeRelease.indexDigest = 'not-a-digest'; }, /OCI index digest/],
  ['missing native release platform', (x) => { x.runtimeRelease.platforms.pop(); }, /cover exactly/],
  ['duplicate native release platform', (x) => { x.runtimeRelease.platforms[1].architecture = 'amd64'; }, /repeats/],
  ['attestation substituted for native platform', (x) => {
    x.runtimeRelease.platforms[0].os = x.runtimeRelease.platforms[0].architecture = 'unknown';
  }, /unsupported platform/],
  ['missing verified config digest', (x) => { delete x.runtimeRelease.platforms[0].configDigest; }, /manifest and config digests/],
  ['config reuses a native descriptor digest', (x) => {
    x.runtimeRelease.platforms[0].configDigest = x.runtimeRelease.platforms[1].manifestDigest;
  }, /must be distinct/],
  ['no ARM64 execution', (x) => { x.observations.pop(); }, /cover exactly/],
  ['duplicate ARM64 execution', (x) => { x.observations[0].architecture = 'arm64'; }, /repeats/],
  ['only manifest inspection', (x) => { x.observations[0].executed = false; }, /execution evidence is required/],
  ['tag-only executed image', (x) => { x.observations[0].imageRef = `${image}:2.2.24`; }, /pinned runtime index/],
  ['different executed index', (x) => { x.observations[0].indexDigest = digest('3'); }, /pinned runtime index/],
  ['different executed child', (x) => { x.observations[0].manifestDigest = digest('3'); }, /pinned runtime index/],
  ['different executed config', (x) => { x.observations[0].configDigest = digest('3'); }, /pinned runtime index/],
  ['swapped execution architecture labels', (x) => {
    x.observations[0].architecture = 'arm64';
    x.observations[1].architecture = 'amd64';
  }, /pinned runtime index/],
  ['mutable Verifier source release', (x) => { x.verifierRelease.immutable = false; }, /immutable release/],
  ['Verifier source tag differs from lock', (x) => { x.verifierRelease.tag = 'v4.2.14'; }, /Verifier source differs/],
  ['wheel does not come from PyPI', (x) => { x.verifierRelease.wheel.registry = 'github.com'; }, /published capability-verifier wheel/],
  ['wrong published wheel distribution', (x) => { x.verifierRelease.wheel.name = 'livingproof'; }, /published capability-verifier wheel/],
  ['wrong published wheel version', (x) => { x.verifierRelease.wheel.version = '4.2.13'; }, /published Verifier wheel differs/],
  ['wrong published wheel digest', (x) => { x.verifierRelease.wheel.digest = digest('3'); }, /published Verifier wheel differs/],
  ['wrong published wheel source commit', (x) => { x.verifierRelease.wheel.source.sourceSha = sha('3'); }, /wheel source provenance differs/],
  ['missing installed distribution', (x) => { delete x.observations[0].installedVerifier; }, /installed Verifier is missing/],
  ['wrong installed distribution', (x) => { x.observations[0].installedVerifier.name = 'livingproof-capability-report'; }, /installed Verifier differs/],
  ['wrong installed version', (x) => { x.observations[0].installedVerifier.version = '4.2.13'; }, /installed Verifier differs/],
  ['wrong installed wheel digest', (x) => { x.observations[0].installedVerifier.wheelDigest = digest('3'); }, /installed Verifier differs/],
  ['no installed wheel provenance', (x) => { delete x.observations[0].installedVerifier.source; }, /installed Verifier provenance is missing/],
  ['wrong installed wheel source tag', (x) => { x.observations[0].installedVerifier.source.tag = 'v4.2.15'; }, /installed Verifier provenance differs/],
  ['wrong entry point group', (x) => { x.observations[0].installedVerifier.verifyEntry.group = 'console_scripts'; }, /verify entry point/],
  ['wrong entry point name', (x) => { x.observations[0].installedVerifier.verifyEntry.name = 'report'; }, /verify entry point/],
  ['wrong entry point value', (x) => { x.observations[0].installedVerifier.verifyEntry.value = 'capability_verifier.plugin:main'; }, /verify entry point/],
  ['wrong entry point owner', (x) => { x.observations[0].installedVerifier.verifyEntry.owner = 'livingproof'; }, /verify entry point/],
  ['checkout shadows installed module', (x) => {
    x.observations[0].installedVerifier.verifyEntry.modulePath = '/work/checkout/src/capability_verifier/plugin.py';
  }, /verify entry point/],
]) {
  test(`refuses ${name}`, () => {
    const input = contract();
    mutate(input);
    assert.throws(() => validateSharedRuntimeContract(input), error);
  });
}

// Identity comes from Living Proof's immutable v2.2.23 release and the digest-verified
// public registry index, native manifests and configs. This offline test does not run it.
test('published Living Proof v2.2.23 is insufficient without installed Verifier evidence', () => {
  const input = contract();
  const indexDigest = 'sha256:8428108a47adea658c177fe453550045bf875e770ca4986a6a43aa81450422a0';
  const imageRef = `${image}:2.2.23@${indexDigest}`;
  Object.assign(input.runtimeRelease, {
    tag: 'v2.2.23',
    sourceSha: '2ea603100b68394c1864596804aa3f3f96cd5765',
    imageRef,
    indexDigest,
    platforms: [
      {
        os: 'linux',
        architecture: 'amd64',
        manifestDigest: 'sha256:2900bb77dd4286f4bd36e841074152b6371c5d504a12418080a49cb3d718be67',
        configDigest: 'sha256:8bc7bcc6dd13a74cb65e1609eeaa15d3fcd33e54860180e4128f77f89c523cee',
      },
      {
        os: 'linux',
        architecture: 'arm64',
        manifestDigest: 'sha256:013cef97b67a9ae37848f47d2185a3a871bce4cb2045df121f45e71c4e40f1b1',
        configDigest: 'sha256:8166f483235cb0d03b844c96361d3446058339cff4699c33268df43d1028397f',
      },
    ],
  });
  input.expected.runtimeImageRef = imageRef;
  input.expected.runtimeSourceSha = input.runtimeRelease.sourceSha;
  input.observations = input.runtimeRelease.platforms.map((platform) => ({
    ...platform,
    executed: false,
    imageRef,
    indexDigest,
  }));
  assert.throws(() => validateSharedRuntimeContract(input), /execution evidence is required/);
  // Counterfactual: even with a successful process observation, no installed wheel can be supplied.
  input.observations[0].executed = true;
  assert.throws(() => validateSharedRuntimeContract(input), /installed Verifier is missing/);
});
