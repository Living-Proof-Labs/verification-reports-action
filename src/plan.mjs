// SPDX-License-Identifier: Apache-2.0
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { matrixFor, planDefinitions, ReportError } from './definitions.mjs';
import { resolveCallerEvaluators } from './evaluators.mjs';
import { githubProvenanceClient } from './github-provenance.mjs';
import { writeGithubOutput } from './github-output.mjs';
import { assertPinnedInputs, checkPin, fixtureProvenance, ignoredEvaluatorNotice, resolvedTrialInputs } from './provenance.mjs';

const RUNTIME_PIN = new URL('../tools/image-reporter/Dockerfile', import.meta.url);
const RUNTIME_FROM = /^FROM (ghcr\.io\/living-proof-labs\/livingproof):((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))@(sha256:[0-9a-f]{64})$/;

async function resolveSharedTrialImage(resolver) {
  const from = readFileSync(RUNTIME_PIN, 'utf8').split(/\r?\n/).filter(line => /^\s*FROM\b/i.test(line));
  const pin = from.length === 1 ? RUNTIME_FROM.exec(from[0]) : null;
  if (!pin) throw new ReportError('The shared trial image must be pinned by stable tag and digest in the Action Dockerfile.');
  const [, image, version, digest] = pin;
  const releasePin = {
    name: 'livingproof-trial-runtime',
    repository: 'Living-Proof-Labs/livingproof',
    tag: `v${version}`,
    kind: 'image',
    image,
    paths: [],
  };
  const release = checkPin(releasePin, await resolver.resolve(releasePin));
  if (release.digest !== digest) {
    throw new ReportError(`The shared trial image digest differs from the Action pin: expected ${digest}, found ${release.digest}.`);
  }
  return { image: `${image}:${version}@${digest}`, release };
}

export async function writePlan(env = process.env, root = process.cwd(), client = null) {
  const inputs = {
    definitions: env.INPUT_DEFINITIONS,
    repository: env.INPUT_REPOSITORY,
    ref: env.INPUT_REF,
  };
  const plan = planDefinitions(inputs, env, root, { tagRef: true });
  const resolver = client ?? githubProvenanceClient(env);
  await assertRunRef(plan.robot, resolver);
  const declared = resolveCallerEvaluators(env.INPUT_EVALUATORS ?? '', root);
  for (const item of plan.definitions) {
    const notice = ignoredEvaluatorNotice(item.lock);
    if (notice) console.error(notice);
    if (item.execution === 'fixture') item.provenance = fixtureProvenance(item);
    else item.provenance = await assertPinnedInputs(item, resolver);
  }
  const verifierCount = plan.definitions.filter((item) => item.execution === 'capability-verifier').length;
  const trialRuntime = env.INPUT_SHARED_TRIAL_IMAGE === 'true' && verifierCount > 0
    ? await resolveSharedTrialImage(resolver)
    : null;
  const serialised = {
    ...(trialRuntime ? { trialRuntime } : {}),
    evaluators: { lines: declared.lines, input: declared.input },
    robot: plan.robot,
    definitions: plan.definitions.map((item) => ({
      id: item.id,
      path: item.path,
      lockPath: item.lockPath,
      procedure: item.procedure,
      scenario: item.scenario,
      configurations: item.configurations,
      execution: item.execution,
      robot: item.robot,
      callerRepository: item.callerRepository,
      artifactPrefix: item.artifactPrefix,
      workflow: item.workflow,
      lock: item.lock,
      sources: item.sources ?? null,
      provenance: item.provenance,
    })),
  };
  const planPath = env.INPUT_PLAN_PATH || path.join(root, 'artifacts', 'verification-plan', 'plan.json');
  mkdirSync(path.dirname(planPath), { recursive: true });
  writeFileSync(planPath, `${JSON.stringify(serialised, null, 2)}\n`, 'utf8');
  const fixture = matrixFor(plan, 'fixture');
  const hallway = trialMatrix(plan, 'walk-hallway', trialRuntime);
  const scenario = trialMatrix(plan, 'scenario', trialRuntime);
  const outputs = {
    fixture: JSON.stringify(fixture),
    fixture_count: String(fixture.length),
    hallway: JSON.stringify(hallway),
    hallway_count: String(hallway.length),
    scenario: JSON.stringify(scenario),
    scenario_count: String(scenario.length),
    'plan-path': planPath,
    evaluators: declared.input,
    evaluators_run: declared.run && verifierCount > 0 ? 'true' : 'false',
  };
  writeGithubOutput(env, outputs);
  return { plan: serialised, outputs, planPath };
}

async function assertRunRef(robot, resolver) {
  if (!robot.runRef) return;
  const commit = await resolver.tagCommit(robot.callerRepository, robot.runRef);
  if (commit === null) {
    throw new ReportError(
      `ref ${robot.runRef} is not a tag in ${robot.callerRepository}. expected an existing release tag at the checked-out commit ${robot.callerSha}.`
    );
  }
  if (commit !== robot.callerSha) {
    throw new ReportError(
      `ref ${robot.runRef} points at ${commit}, not the checked-out commit ${robot.callerSha}. A release ref must be the tag of the commit under test.`
    );
  }
}

function trialMatrix(plan, procedure, trialRuntime) {
  return matrixFor(plan, 'capability-verifier', procedure).map((row) => {
    const item = plan.definitions.find((entry) => entry.id === row.id);
    const inputs = resolvedTrialInputs(item?.provenance);
    // The released reusable workflow has only this slot. It will refuse a
    // shared image until Verifier #377 separates the image from the package pin.
    if (trialRuntime) inputs.verifier_image = trialRuntime.image;
    return { ...row, ...inputs };
  });
}

if (import.meta.url === `file://${process.argv[1]}`) {
  try {
    const result = await writePlan();
    console.log(
      `Planned ${result.plan.definitions.length} definition(s) for ${result.plan.robot.repository}@${result.plan.robot.ref}`
    );
  } catch (error) {
    console.error(error.message);
    process.exit(1);
  }
}
