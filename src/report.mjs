// SPDX-License-Identifier: Apache-2.0
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { ReportError, assertConfigurationSlug, sha256 } from './definitions.mjs';
import { fixtureProvenance } from './provenance.mjs';

export const REPORT_FILES = ['report.html', 'report.md', 'report.json', 'report.txt'];

function createdStamp(env) {
  const supplied = (env.VERIFICATION_CREATED ?? '').trim();
  if (supplied) return supplied;
  return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
}

export function readSummaries(report, where) {
  if (!report || typeof report !== 'object' || Array.isArray(report)) {
    throw new Error(`${where}: report.json must be a JSON object`);
  }
  if (report.report_version !== '1.0.0') {
    throw new Error(
      `${where}: report.json report_version ${JSON.stringify(report.report_version)} is not 1.0.0`
    );
  }
  // A report may carry no run summary, and a summary may carry no grade (#143).
  if (report.summaries === undefined) return [];
  if (!Array.isArray(report.summaries)) {
    throw new Error(`${where}: report.json summaries must be a list`);
  }
  return report.summaries.map((summary, index) => {
    if (!summary || typeof summary !== 'object') {
      throw new Error(`${where}: summaries[${index}] is not an object`);
    }
    if (!summary.system || typeof summary.system.id !== 'string') {
      throw new Error(`${where}: summaries[${index}].system.id is missing`);
    }
    if (typeof summary.capability !== 'string' || !summary.capability) {
      throw new Error(`${where}: summaries[${index}].capability is missing`);
    }
    return summary;
  });
}

export function buildRunRecord({ item, configuration, env, version }) {
  const server = (env.GITHUB_SERVER_URL ?? 'https://github.com').replace(/\/$/, '');
  const tested = item.robot;
  const caller = item.callerRepository || tested.repository;
  const runId = String(env.GITHUB_RUN_ID ?? 'local');
  const releases = item.lock?.releases && typeof item.lock.releases === 'object' ? item.lock.releases : {};
  const withUrls = {};
  for (const [name, release] of Object.entries(releases)) {
    if (!release || typeof release !== 'object') continue;
    const entry = { ...release };
    if (typeof release.repository === 'string' && typeof release.tag === 'string') {
      entry.url = `${server}/${release.repository}/releases/tag/${release.tag}`;
    }
    withUrls[name] = entry;
  }
  return {
    fixture: item.execution === 'fixture',
    robot: {
      repository: tested.repository,
      commit: tested.ref,
      configuration,
      url: `${server}/${tested.repository}/tree/${tested.ref}`,
    },
    variant: item.id,
    verification: item.id,
    procedure: item.procedure,
    run: {
      id: runId,
      url: `${server}/${caller}/actions/runs/${runId}`,
      created: createdStamp(env),
    },
    commit: {
      sha: tested.ref,
      url: `${server}/${tested.repository}/commit/${tested.ref}`,
    },
    // The ref under test as given; the fixture run always records its commit.
    ref: item.execution === 'fixture' ? tested.ref : tested.runRef || tested.ref,
    releases: withUrls,
    definition: item.path,
    version: version ?? '',
    // The Reporter version that rendered this run: the image's for a fixture run, the lock's
    // reporter image for a verifier run.
    capability_report_release:
      item.execution === 'fixture' ? reporterVersion() : lockedReporterRelease(item.lock),
    declared_robot: item.lock?.robot ?? {},
    inputs: Array.isArray(item.provenance)
      ? item.provenance
      : item.execution === 'fixture'
        ? fixtureProvenance(item)
        : [],
  };
}

const STATUS_PHRASE = {
  verified: 'verified (attestation matched)',
  'not-published': 'not-published (no attestation published; commit checked)',
  resolved: 'resolved (no published commit; tag peeled)',
  fixture: 'fixture (this repository\'s fixture; release not checked)',
};

/** One glanceable line. The status word is the provenance enum. */
export function pinnedInputLine(input) {
  const phrase = STATUS_PHRASE[input?.status] ?? String(input?.status ?? '');
  return `${input?.name}: ${phrase}`;
}

export function pinnedInputsText(inputs) {
  const lines = (inputs ?? []).map((input) => pinnedInputLine(input));
  return ['## Pinned inputs', '', ...lines, ''].join('\n');
}

function spliceMarked(text, section) {
  const start = '<!-- pinned-inputs -->';
  const end = '<!-- /pinned-inputs -->';
  const block = `${start}\n${section}${end}\n`;
  const pattern = new RegExp(`${start}[\\s\\S]*?${end}\\n?`);
  if (pattern.test(text)) return text.replace(pattern, block);
  return `${text.replace(/\s*$/, '\n')}${block}`;
}

function splicePlain(text, section) {
  const heading = '## Pinned inputs\n';
  const start = text.indexOf(heading);
  const base = start === -1 ? text : text.slice(0, start);
  return `${base.replace(/\s*$/, '\n')}${section}`;
}

// Preserve numeric spellings in hashed nested content (Python distinguishes 27.0
// from 27 when canonicalizing the source bundle). Only replace the caller field.
export function withReportInputs(text, inputs) {
  const parsed = JSON.parse(text);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new ReportError('report.json must be an object');
  }
  const raw = text.trim();
  const fields = [];
  let start = 1;
  let depth = 0;
  let quoted = false;
  let escaped = false;
  for (let i = 1; i < raw.length - 1; i++) {
    const ch = raw[i];
    if (quoted) {
      if (escaped) escaped = false;
      else if (ch === '\\') escaped = true;
      else if (ch === '"') quoted = false;
    } else if (ch === '"') quoted = true;
    else if (ch === '{' || ch === '[') depth++;
    else if (ch === '}' || ch === ']') depth--;
    else if (ch === ',' && depth === 0) {
      fields.push(raw.slice(start, i));
      start = i + 1;
    }
  }
  fields.push(raw.slice(start, -1));
  const kept = fields.filter((field) => {
    if (!field.trim()) return false;
    const key = field.match(/^\s*("(?:\\.|[^"\\])*")\s*:/);
    if (!key) throw new ReportError('Invalid report field');
    return JSON.parse(key[1]) !== 'inputs';
  });
  kept.push(`\n"inputs": ${JSON.stringify(inputs)}`);
  return `{${kept.join(',')}\n}\n`;
}


/** The pinned reporter's command: the repository's dev install when present, else PATH. */
export function reporterCommand() {
  const venv = fileURLToPath(new URL('../.venv/bin/livingproof-capability-report', import.meta.url));
  return existsSync(venv) ? venv : 'livingproof-capability-report';
}

/** The package version in `livingproof-capability-report --version`, for example `5.0.12`. */
export function parseReporterVersion(output) {
  const first = String(output ?? '').split('\n')[0] ?? '';
  return /\bversion (\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]+)?)\s*$/.exec(first.trim())?.[1] ?? '';
}

/** The version of the Reporter this run renders fixture reports with (the image's, #169). */
export function reporterVersion() {
  let output;
  try {
    output = execFileSync(reporterCommand(), ['--version'], { stdio: 'pipe', encoding: 'utf8' });
  } catch (error) {
    const detail = `${error.stderr || error.stdout || error.message}`.trim();
    throw new Error(`the Reporter could not report its version. ${detail}`);
  }
  const version = parseReporterVersion(output);
  if (!version) throw new Error(`the Reporter printed no version: ${JSON.stringify(output)}`);
  return version;
}

/** The Reporter release a verifier run's lock names: that reporter image drew its report. */
function lockedReporterRelease(lock) {
  const tag = lock?.releases?.reporter?.tag;
  return typeof tag === 'string' ? tag.replace(/^v/, '') : '';
}

/**
 * The command that re-renders report.html. With an image, the lock's reporter image runs
 * it (the reporter that drew report.json); without one, the Action's reporter does, which
 * is the reporter that drew a fixture run's report files.
 */
function pinnedInputsRender(directory, work, image) {
  if (!image) {
    return [
      reporterCommand(),
      [
        'render',
        path.join(directory, 'report.json'),
        '--format',
        'html',
        '--pinned-inputs',
        path.join(work, 'pins.json'),
        '-o',
        path.join(work, 'report.html'),
      ],
    ];
  }
  // Same shape as evaluators_run.py: the image's entrypoint is the reporter CLI; run it
  // as this user so the collect job can read what it writes under /out.
  const uid = typeof process.getuid === 'function' ? process.getuid() : 0;
  const gid = typeof process.getgid === 'function' ? process.getgid() : 0;
  return [
    'docker',
    [
      'run',
      '--rm',
      '--user',
      `${uid}:${gid}`,
      '-w',
      '/out',
      '-v',
      `${path.resolve(directory)}:/report:ro`,
      '-v',
      `${path.resolve(work)}:/out`,
      image,
      'render',
      '/report/report.json',
      '--format',
      'html',
      '--pinned-inputs',
      '/out/pins.json',
      '-o',
      '/out/report.html',
    ],
  ];
}

/** Re-render report.html from the stored report.json with the reporter's Pinned inputs. */
function renderHtmlWithPins(directory, inputs, image) {
  const work = mkdtempSync(path.join(tmpdir(), 'vra-pins-'));
  const output = path.join(work, 'report.html');
  writeFileSync(path.join(work, 'pins.json'), JSON.stringify(inputs));
  const [command, args] = pinnedInputsRender(directory, work, image);
  try {
    execFileSync(command, args, { stdio: 'pipe', encoding: 'utf8' });
    writeFileSync(path.join(directory, 'report.html'), readFileSync(output));
  } catch (error) {
    const detail = `${error.stderr || error.stdout || error.message}`.trim();
    const who = image ? `the lock's reporter image ${image}` : 'the pinned reporter';
    throw new Error(`${who} could not render report.html with Pinned inputs. ${detail}`);
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}

/**
 * Stamp the resolved pins into report.json, report.md and report.txt, and re-render
 * report.html with Pinned inputs. In a real run, pass the lock's reporter image as
 * reporterImage so the page comes from the reporter that drew report.json.
 */
export function stampReportInputs(directory, inputs, { reporterImage } = {}) {
  if (!Array.isArray(inputs)) return;
  const reportPath = path.join(directory, 'report.json');
  writeFileSync(reportPath, withReportInputs(readFileSync(reportPath, 'utf8'), inputs), 'utf8');
  const markdown = pinnedInputsText(inputs);
  const markdownFile = path.join(directory, 'report.md');
  writeFileSync(markdownFile, spliceMarked(readFileSync(markdownFile, 'utf8'), markdown), 'utf8');
  const textFile = path.join(directory, 'report.txt');
  writeFileSync(textFile, splicePlain(readFileSync(textFile, 'utf8'), markdown), 'utf8');
  if (inputs.length > 0) renderHtmlWithPins(directory, inputs, reporterImage);
}

export function listFiles(directory) {
  const found = [];
  const walk = (current) => {
    for (const name of readdirSync(current, { withFileTypes: true })) {
      const absolute = path.join(current, name.name);
      if (name.isDirectory()) walk(absolute);
      else if (name.isFile() && name.name !== 'SHA256SUMS') found.push(absolute);
    }
  };
  walk(directory);
  return found.sort();
}

export function writeChecksums(directory) {
  const lines = listFiles(directory).map((absolute) => {
    const relative = path.relative(directory, absolute).split(path.sep).join('/');
    return `${sha256(readFileSync(absolute))}  ${relative}`;
  });
  writeFileSync(path.join(directory, 'SHA256SUMS'), `${lines.join('\n')}\n`, 'utf8');
}

export function assertChecksums(directory) {
  const sums = path.join(directory, 'SHA256SUMS');
  const text = readFileSync(sums, 'utf8');
  const lines = text.split('\n').filter((line) => line.length > 0);
  if (lines.length === 0) throw new Error(`${directory}: SHA256SUMS is empty`);
  for (const line of lines) {
    const match = line.match(/^([0-9a-f]{64})  (.+)$/);
    if (!match) throw new Error(`${directory}: SHA256SUMS has an unreadable line`);
    const absolute = path.join(directory, match[2]);
    const digest = sha256(readFileSync(absolute));
    if (digest !== match[1]) {
      throw new Error(`${absolute}: sha256 is ${digest}, not ${match[1]}`);
    }
  }
}

export function writeConfiguration(directory, { files, evidence, runRecord }) {
  rmSync(directory, { recursive: true, force: true });
  mkdirSync(directory, { recursive: true });
  for (const [name, contents] of Object.entries(files)) {
    writeFileSync(path.join(directory, name), contents, 'utf8');
  }
  stampReportInputs(directory, runRecord.inputs);
  if (evidence) copyTree(evidence, path.join(directory, 'evidence'));
  writeFileSync(path.join(directory, 'run.json'), `${JSON.stringify(runRecord, null, 2)}\n`, 'utf8');
  writeChecksums(directory);
  assertChecksums(directory);
  for (const name of REPORT_FILES) {
    if (!readFileSync(path.join(directory, name), 'utf8')) {
      throw new Error(`${directory}: ${name} is empty`);
    }
  }
}

function copyTree(source, destination) {
  mkdirSync(destination, { recursive: true });
  for (const name of readdirSync(source, { withFileTypes: true })) {
    const from = path.join(source, name.name);
    const to = path.join(destination, name.name);
    if (name.isDirectory()) copyTree(from, to);
    else if (name.isFile()) writeFileSync(to, readFileSync(from));
  }
}

export function copyTreeContents(source, destination) {
  copyTree(source, destination);
}

/** Check every written report.json and its SHA256SUMS. A report needs no grade (#143). */
export function checkReports(outputDir, plan) {
  for (const item of plan.definitions) {
    for (const configuration of item.configurations) {
      assertConfigurationSlug(configuration, item.path ?? 'collect');
      const directory = path.join(outputDir, item.id, configuration);
      const reportPath = path.join(directory, 'report.json');
      readSummaries(JSON.parse(readFileSync(reportPath, 'utf8')), reportPath);
      assertChecksums(directory);
    }
  }
}

export function actionOutputs(reportPath) {
  return { 'report-path': reportPath, status: 'ok' };
}
