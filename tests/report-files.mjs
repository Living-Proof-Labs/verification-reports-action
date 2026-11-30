// SPDX-License-Identifier: Apache-2.0
// Test helper: real reporter output a collect or provenance test feeds the action.
// The action itself renders no report (#75). The pinned reporter renders these from the
// hand-written fixture bundle with the summary's capability, system and grade (#129).
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const BUNDLE = path.join(ROOT, 'tests/fixtures/robot/expected/fixture-hallway/stock/bundle.json');
const rendered = new Map();

function reporter() {
  const venv = path.join(ROOT, '.venv/bin/livingproof-capability-report');
  return existsSync(venv) ? venv : 'livingproof-capability-report';
}

function bundleFor(summary) {
  const bundle = JSON.parse(readFileSync(BUNDLE, 'utf8'));
  const [result] = bundle.results;
  const [run] = bundle.assessment.runs;
  const system = { id: summary.system.id, version: '0.0.0' };
  for (const spec of [result.spec, run.spec]) spec.capability = summary.capability;
  result.system = system;
  run.system = system;
  result.decision.status = summary.grade;
  bundle.assessment.decisions[0].status = summary.grade;
  Object.assign(run, {
    capability: summary.capability,
    grade: summary.grade,
    k: summary.k ?? 0,
    n: summary.n ?? 1,
    required_passes: summary.required_passes ?? 1,
  });
  return bundle;
}

export function reportFiles(summary) {
  const key = JSON.stringify(summary);
  if (!rendered.has(key)) {
    const work = mkdtempSync(path.join(tmpdir(), 'vra-report-files-'));
    try {
      const manifest = path.join(work, 'bundle.json');
      writeFileSync(manifest, JSON.stringify(bundleFor(summary)));
      const files = {};
      for (const [format, name] of [
        ['json', 'report.json'],
        ['markdown', 'report.md'],
        ['html', 'report.html'],
      ]) {
        execFileSync(reporter(), ['render', manifest, '--format', format, '-o', path.join(work, name)]);
        files[name] = readFileSync(path.join(work, name), 'utf8');
      }
      files['report.txt'] = execFileSync(reporter(), ['render', path.join(work, 'report.json')], {
        encoding: 'utf8',
      });
      rendered.set(key, files);
    } finally {
      rmSync(work, { recursive: true, force: true });
    }
  }
  return { ...rendered.get(key) };
}
