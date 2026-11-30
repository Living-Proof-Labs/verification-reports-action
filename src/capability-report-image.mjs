// SPDX-License-Identifier: Apache-2.0
// Resolve the reporter image for the capability-report-release input (#118).
//
// The value is the reporter's package version without a v, for example 3.27.10.
// The image is ghcr.io/living-proof-labs/livingproof-capability-report:<version>,
// pinned by the digest release v<version> publishes, after the registry confirms
// that digest for the tag. The default and an override take this one path. The
// image is pulled, and CAPABILITY_REPORT_RELEASE and CAPABILITY_REPORT_IMAGE are
// exported for later steps (tools/in-capability-report-image.sh, run.json and the
// report).
import { execFileSync } from 'node:child_process';
import { appendFileSync } from 'node:fs';
import { ReportError } from './definitions.mjs';
import { githubProvenanceClient } from './github-provenance.mjs';

export const IMAGE = 'ghcr.io/living-proof-labs/livingproof-capability-report';
export const REPOSITORY = 'Living-Proof-Labs/livingproof-capability-report';
// The version this Action release was tested with, and the digest its release publishes.
export const TESTED = {
  version: '3.27.10',
  digest: 'sha256:9c43816728dc335e6262f8be11c82be26ab82be64ca3a773add4cc7145ba36d3',
};

const VERSION = /^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$/;

export function checkRelease(value) {
  if (typeof value === 'string' && VERSION.test(value)) return value;
  const found = JSON.stringify(value ?? '');
  const hint = typeof value === 'string' && value.startsWith('v') ? ' Give it without the leading v.' : '';
  throw new ReportError(
    `capability-report-release must be a package version such as 3.27.10, found ${found}.${hint}`
  );
}

export function checkedImage(version, resolved) {
  if (!resolved?.releaseFound) {
    throw new ReportError(
      `capability-report-release ${version}: no release v${version} in ${REPOSITORY}.`
    );
  }
  const digest = resolved.publishedDigest;
  if (!digest) {
    throw new ReportError(
      `capability-report-release ${version}: release v${version} publishes no image digest for ${IMAGE}.`
    );
  }
  if (resolved.imageDigest !== digest) {
    throw new ReportError(
      `capability-report-release ${version}: registry digest ${resolved.imageDigest} for ${IMAGE}:${version} differs from the digest the release publishes, ${digest}.`
    );
  }
  if (version === TESTED.version && digest !== TESTED.digest) {
    throw new ReportError(
      `capability-report-release ${version}: release digest ${digest} differs from the tested digest ${TESTED.digest}.`
    );
  }
  return { version, digest, image: `${IMAGE}:${version}@${digest}` };
}

export async function resolveImage(value, env = process.env, fetchImpl = globalThis.fetch) {
  const version = checkRelease(value);
  const resolved = await githubProvenanceClient(env, fetchImpl).resolve({
    name: 'livingproof-capability-report',
    repository: REPOSITORY,
    tag: `v${version}`,
    image: IMAGE,
    kind: 'image',
  });
  return checkedImage(version, resolved);
}

async function main() {
  const env = process.env;
  const { version, image } = await resolveImage(env.INPUT_CAPABILITY_REPORT_RELEASE, env);
  execFileSync('docker', ['pull', '--quiet', image], { stdio: 'inherit' });
  const reported = execFileSync('docker', ['run', '--rm', image, '--version'], { encoding: 'utf8' });
  if (!reported.includes(`version ${version}`)) {
    throw new ReportError(`${image} reports ${JSON.stringify(reported.trim())}, expected version ${version}.`);
  }
  console.log(`livingproof-capability-report ${version}: ${image}`);
  if (env.GITHUB_ENV) {
    appendFileSync(env.GITHUB_ENV, `CAPABILITY_REPORT_RELEASE=${version}\nCAPABILITY_REPORT_IMAGE=${image}\n`);
  }
}

if (import.meta.url === `file://${process.argv[1]}`) {
  main().catch((error) => {
    console.error(error instanceof ReportError ? error.message : error);
    process.exit(1);
  });
}
