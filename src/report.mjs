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
  if (!Array.isArray(report.summaries) || report.summaries.length === 0) {
    throw new Error(`${where}: report.json has no summaries`);
  }
  return report.summaries.map((summary, index) => {
    if (!summary || typeof summary !== 'object') {
      throw new Error(`${where}: summaries[${index}] is not an object`);
    }
    if (typeof summary.grade !== 'string' || !/^[A-Z][A-Z0-9_]*$/.test(summary.grade)) {
      throw new Error(`${where}: summaries[${index}].grade is missing`);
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

// The caller checkout only holds the caller's tags, so a run of another repository gets none.
function sameCaller(caller, tested) {
  return String(caller).toLowerCase() === String(tested.repository).toLowerCase();
}

function commitRecord(server, tested, callerRoot) {
  const record = { sha: tested.ref, url: `${server}/${tested.repository}/commit/${tested.ref}` };
  const tag = releaseTag(tested.ref, callerRoot);
  if (tag) record.tag = tag;
  return record;
}

const RELEASE_TAG = /^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$/;

/**
 * The highest release tag (vX.Y.Z) whose peeled commit is `commit`, read from the
 * caller checkout, or null. The reporter shows it as commit.tag (#118); its image has
 * no git, so the site step no longer resolves tags itself.
 */
export function releaseTag(commit, gitDir) {
  if (!gitDir || !/^[0-9a-f]{40}$/.test(commit ?? '')) return null;
  const git = (...args) => {
    try {
      return execFileSync('git', ['-C', gitDir, ...args], {
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'ignore'],
      }).trim();
    } catch {
      return '';
    }
  };
  const found = git('tag', '--list', '--points-at', commit)
    .split('\n')
    .filter((name) => RELEASE_TAG.test(name) && git('rev-parse', `refs/tags/${name}^{commit}`) === commit);
  if (found.length === 0) return null;
  const key = (name) => name.slice(1).split('.').map(Number);
  return found.sort((a, b) => {
    const [x, y] = [key(a), key(b)];
    return x[0] - y[0] || x[1] - y[1] || x[2] - y[2];
  }).at(-1);
}

export function buildRunRecord({ item, configuration, summary, env, version }) {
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
    outcome: [
      {
        capability: summary.capability,
        system: summary.system.id,
        grade: summary.grade,
        passed: summary.k ?? null,
        trials: summary.n ?? null,
        required: summary.required_passes ?? null,
      },
    ],
    run: {
      id: runId,
      url: `${server}/${caller}/actions/runs/${runId}`,
      created: createdStamp(env),
    },
    commit: commitRecord(server, tested, sameCaller(caller, tested) ? env.INPUT_CALLER_ROOT : null),
    releases: withUrls,
    definition: item.path,
    version: version ?? '',
    declared_robot: item.lock?.robot ?? {},
    capability_report_release: env.CAPABILITY_REPORT_RELEASE ?? '',
    inputs: Array.isArray(item.provenance)
      ? item.provenance
      : item.execution === 'fixture'
        ? fixtureProvenance(item)
        : [],
  };
}

/** The pinned inputs the report shows: the run's pins, then the reporter version installed. */
export function stampedInputs(runRecord) {
  const inputs = Array.isArray(runRecord.inputs) ? runRecord.inputs : [];
  const release = runRecord.capability_report_release;
  if (!release) return inputs;
  return [...inputs, { name: `livingproof-capability-report ${release}`, status: 'installed' }];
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


function pythonHasPinnedReporter(bin) {
  try {
    execFileSync(bin, ['-c', 'import livingproof_capability_report.pinned_inputs'], { stdio: 'pipe' });
    return true;
  } catch {
    return false;
  }
}

function localReporterPython() {
  const candidates = [];
  if (process.env.LIVINGPROOF_PYTHON) candidates.push(process.env.LIVINGPROOF_PYTHON);
  const venv = fileURLToPath(new URL('../.venv/bin/python', import.meta.url));
  if (existsSync(venv)) candidates.push(venv);
  candidates.push('python3', 'python');
  const tried = new Set();
  for (const bin of candidates) {
    if (tried.has(bin)) continue;
    tried.add(bin);
    if (pythonHasPinnedReporter(bin)) return bin;
  }
  throw new Error(
    'the reporter is not available. In the Action, src/capability-report-image.mjs resolves its image; locally, install the dev group so Python can import livingproof_capability_report.'
  );
}

/**
 * The reporter's Python as [command, leading args]. In the Action this is python in
 * the image capability-report-release resolved (#118); outside it, a local install.
 */
export function reporterPython(env = process.env) {
  if (env.CAPABILITY_REPORT_IMAGE) {
    return ['bash', [fileURLToPath(new URL('../tools/in-capability-report-image.sh', import.meta.url)), '--python']];
  }
  return [localReporterPython(), []];
}

function stampHtmlWithReporter(htmlFile, inputs) {
  const script = fileURLToPath(new URL('./stamp_pinned_inputs_html.py', import.meta.url));
  const work = mkdtempSync(path.join(tmpdir(), 'vra-pins-'));
  const pinsFile = path.join(work, 'pins.json');
  writeFileSync(pinsFile, JSON.stringify(inputs));
  try {
    const [command, leading] = reporterPython();
    execFileSync(command, [...leading, script, htmlFile, pinsFile], { stdio: 'pipe', encoding: 'utf8' });
  } catch (error) {
    const detail = `${error.stderr || error.stdout || error.message}`.trim();
    throw new Error(`pinned reporter failed to stamp report.html. ${detail}`);
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}

export function stampReportInputs(directory, inputs) {
  if (!Array.isArray(inputs)) return;
  const reportPath = path.join(directory, 'report.json');
  writeFileSync(reportPath, withReportInputs(readFileSync(reportPath, 'utf8'), inputs), 'utf8');
  const markdown = pinnedInputsText(inputs);
  const markdownFile = path.join(directory, 'report.md');
  writeFileSync(markdownFile, spliceMarked(readFileSync(markdownFile, 'utf8'), markdown), 'utf8');
  const textFile = path.join(directory, 'report.txt');
  writeFileSync(textFile, splicePlain(readFileSync(textFile, 'utf8'), markdown), 'utf8');
  stampHtmlWithReporter(path.join(directory, 'report.html'), inputs);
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
  stampReportInputs(directory, stampedInputs(runRecord));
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

export function gradeMap(outputDir, plan) {
  const grades = {};
  for (const item of plan.definitions) {
    for (const configuration of item.configurations) {
      assertConfigurationSlug(configuration, item.path ?? 'collect');
      const directory = path.join(outputDir, item.id, configuration);
      const reportPath = path.join(directory, 'report.json');
      const report = JSON.parse(readFileSync(reportPath, 'utf8'));
      const summaries = readSummaries(report, reportPath);
      assertChecksums(directory);
      grades[`${item.id}/${configuration}`] = summaries.map((summary) => summary.grade).join(',');
    }
  }
  return grades;
}

export function outputsFromGrades(grades, reportPath) {
  const values = Object.values(grades);
  const grade = values.length === 1 ? values[0] : JSON.stringify(grades);
  return {
    'report-path': reportPath,
    status: 'ok',
    grade,
    grades: JSON.stringify(grades),
  };
}
