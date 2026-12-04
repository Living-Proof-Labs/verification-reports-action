// SPDX-License-Identifier: Apache-2.0
const RUNTIME_IMAGE = 'ghcr.io/living-proof-labs/livingproof';
const RUNTIME_REPOSITORY = 'Living-Proof-Labs/livingproof';
const VERIFIER_REPOSITORY = 'Living-Proof-Labs/capability-verifier';
const LEGACY_VERIFIER_DIST = 'capability-verifier';
const VERIFY_GROUP = 'livingproof.capability.commands';
const VERIFY_ENTRY = 'capability_verifier.plugin:verify';
const VERIFY_PATH = /^\/opt\/livingproof\/lib\/python3\.\d+\/site-packages\/capability_verifier\/plugin\.py$/;
const TAG = /^v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$/;
const VERSION = /^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$/;
const SOURCE_SHA = /^[0-9a-f]{40}$/;
const DIGEST = /^sha256:[0-9a-f]{64}$/;
const REQUIRED_ARCHITECTURES = ['amd64', 'arm64'];

function requireThat(condition, message) {
  if (!condition) throw new Error(`Shared runtime contract: ${message}`);
}

function object(value, label) {
  const prototype = value !== null && typeof value === 'object'
    ? Object.getPrototypeOf(value)
    : undefined;
  requireThat(prototype === Object.prototype || prototype === null, `${label} is missing or not a record`);
  return value;
}

function matches(value, pattern) {
  return typeof value === 'string' && pattern.exec(value)?.[0] === value;
}

function nativePlatforms(values, label) {
  requireThat(Array.isArray(values) && values.length === REQUIRED_ARCHITECTURES.length,
    `${label} must cover exactly linux/amd64 and linux/arm64`);
  const byArchitecture = new Map();
  for (const value of values) {
    const platform = object(value, label);
    requireThat(platform.os === 'linux' && REQUIRED_ARCHITECTURES.includes(platform.architecture),
      `${label} has an unsupported platform`);
    requireThat(!byArchitecture.has(platform.architecture), `${label} repeats a platform`);
    byArchitecture.set(platform.architecture, platform);
  }
  return byArchitecture;
}

function immutableRelease(record, repository, label) {
  const release = object(record, label);
  requireThat(release.repository === repository && release.immutable === true
    && matches(release.tag, TAG) && matches(release.sourceSha, SOURCE_SHA),
  `${label} must identify an immutable release from ${repository}`);
  return release;
}

function sameVerifierSource(source, verifier, label) {
  const value = object(source, label);
  requireThat(value.repository === verifier.repository && value.tag === verifier.tag
    && value.sourceSha === verifier.sourceSha, `${label} differs from the Verifier release`);
}

/**
 * Compare a lock with normalized, already authenticated release and runtime evidence.
 *
 * runtimeRelease.platforms: Linux descriptors read from the verified public OCI index
 * and its native manifests. Each records architecture, manifestDigest and configDigest.
 * expected.verifierDistribution: the reviewed canonical PyPI distribution name,
 * from the lock rather than the wheel or observation. A legacy lock without this
 * field requires capability-verifier; only an explicit lock selects livingproof-verifier.
 * verifierRelease.wheel: verified public PyPI name, version, digest and source
 * (repository, tag, sourceSha); its version is independent of the image version.
 * observations: exactly one independently collected execution per native platform.
 * Each records the resolved imageRef, indexDigest, manifestDigest and configDigest,
 * plus the installed Verifier receipt and the imported entry point's owning distribution
 * and absolute module path. Wheel identity must come from verified build provenance,
 * not inferred from importlib version or from a filename.
 *
 * This is only a shape and equality check. It does not fetch anything, authenticate
 * attestations, check signatures, inspect images, or establish that a command ran.
 */
export function validateSharedRuntimeContract(input) {
  const { expected, runtimeRelease, verifierRelease, observations } = object(input, 'input');
  const lock = object(expected, 'expected lock');
  const distribution = Object.hasOwn(lock, 'verifierDistribution')
    ? lock.verifierDistribution
    : LEGACY_VERIFIER_DIST;
  requireThat(distribution === LEGACY_VERIFIER_DIST || distribution === 'livingproof-verifier',
    'expected verifierDistribution must be capability-verifier or livingproof-verifier');
  const runtime = immutableRelease(runtimeRelease, RUNTIME_REPOSITORY, 'Living Proof runtime');
  requireThat(matches(runtime.indexDigest, DIGEST), 'runtime OCI index digest is required');
  const runtimeRef = `${RUNTIME_IMAGE}:${runtime.tag.slice(1)}@${runtime.indexDigest}`;
  requireThat(runtime.imageRef === runtimeRef && lock.runtimeImageRef === runtimeRef
    && lock.runtimeSourceSha === runtime.sourceSha, 'runtime image or source differs from the lock');

  const platforms = nativePlatforms(runtime.platforms, 'runtime index');
  const digests = new Set([runtime.indexDigest]);
  for (const { manifestDigest, configDigest } of platforms.values()) {
    requireThat(matches(manifestDigest, DIGEST) && matches(configDigest, DIGEST),
      'native runtime manifest and config digests are required');
    digests.add(manifestDigest);
    digests.add(configDigest);
  }
  requireThat(digests.size === 1 + 2 * platforms.size, 'runtime index, manifests and configs must be distinct');

  const verifier = immutableRelease(verifierRelease, VERIFIER_REPOSITORY, 'Verifier source');
  requireThat(verifier.tag === lock.verifierTag && verifier.sourceSha === lock.verifierSourceSha,
    'Verifier source differs from the lock');
  const wheel = object(verifier.wheel, 'published Verifier wheel');
  requireThat(wheel.registry === 'pypi.org' && wheel.name === distribution
    && matches(wheel.version, VERSION) && matches(wheel.digest, DIGEST),
  `published ${distribution} wheel name, stable version and digest are required`);
  requireThat(wheel.version === lock.verifierVersion && wheel.digest === lock.verifierWheelDigest,
    'published Verifier wheel differs from the lock');
  sameVerifierSource(wheel.source, verifier, 'wheel source provenance');

  for (const [architecture, observation] of nativePlatforms(observations, 'runtime observations')) {
    const label = `linux/${architecture}`;
    const { manifestDigest, configDigest } = platforms.get(architecture);
    requireThat(observation.executed === true, `${label} runtime execution evidence is required`);
    requireThat(observation.imageRef === runtimeRef && observation.indexDigest === runtime.indexDigest
      && observation.manifestDigest === manifestDigest && observation.configDigest === configDigest,
    `${label} execution did not match the pinned runtime index, manifest and config`);

    const installed = object(observation.installedVerifier, `${label} installed Verifier`);
    requireThat(installed.name === distribution && installed.version === wheel.version
      && installed.wheelDigest === wheel.digest, `${label} installed Verifier differs from the locked wheel`);
    sameVerifierSource(installed.source, verifier, `${label} installed Verifier provenance`);

    const entry = object(installed.verifyEntry, `${label} Verifier entry point`);
    requireThat(entry.group === VERIFY_GROUP && entry.name === 'verify' && entry.value === VERIFY_ENTRY
      && entry.owner === distribution && matches(entry.modulePath, VERIFY_PATH),
    `${label} verify entry point is not owned by the installed Verifier`);
  }
  return true;
}
