// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import * as report from '../src/report.mjs';
import { writeConfiguration } from '../src/report.mjs';
import { reportFiles } from './report-files.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const PYTHON = path.join(ROOT, '.venv/bin/python');
const REPORTER = path.join(ROOT, '.venv/bin/livingproof-capability-report');
const REPORT_MJS = path.join(ROOT, 'src/report.mjs');

const FOUR = [
  { name: 'livingproof-capability-report', status: 'verified' },
  { name: 'livingproof-capability-verifier', status: 'not-published' },
  { name: 'livingproof-worlds', status: 'resolved' },
  { name: 'livingproof-sim-mujoco', status: 'fixture' },
];

const HOSTILE = [
  { name: '<script>alert(1)</script>', status: 'verified', extra: '<i>never read</i>' },
  { name: 'a"b\'c&d\ne', status: 'fixture' },
  { name: '</section><section id="pinned-inputs">', status: 'weird<' },
];

// The section the reporter's own command draws for these pins on the same report.json.
function reporterSection(inputs) {
  const directory = mkdtempSync(path.join(tmpdir(), 'vra-pins-cli-'));
  try {
    const reportJson = path.join(directory, 'report.json');
    writeFileSync(
      reportJson,
      report.withReportInputs(
        reportFiles({ capability: 'walk', system: { id: 'robot' }, grade: 'PASS' })['report.json'],
        inputs
      )
    );
    writeFileSync(path.join(directory, 'pins.json'), JSON.stringify(inputs));
    const output = path.join(directory, 'report.html');
    execFileSync(REPORTER, [
      'render', reportJson, '--format', 'html', '--pinned-inputs', path.join(directory, 'pins.json'), '-o', output,
    ]);
    return extractSection(readFileSync(output, 'utf8'));
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}

function extractSection(html) {
  const match = html.match(/<section id="pinned-inputs">[\s\S]*?<\/section>\n?/);
  return match ? match[0] : null;
}

function stampedHtml(inputs) {
  const directory = mkdtempSync(path.join(tmpdir(), 'vra-pins-'));
  try {
    writeConfiguration(directory, {
      files: reportFiles({ capability: 'walk', system: { id: 'robot' }, grade: 'PASS' }),
      evidence: null,
      runRecord: { inputs },
    });
    return readFileSync(path.join(directory, 'report.html'), 'utf8');
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}

function stampOn(html, inputs) {
  const directory = mkdtempSync(path.join(tmpdir(), 'vra-stamp-'));
  try {
    writeFileSync(
      path.join(directory, 'report.json'),
      '{"report_version":"1.0.0","summaries":[{"capability":"walk","system":{"id":"robot"},"grade":"PASS"}]}\n',
    );
    writeFileSync(path.join(directory, 'report.md'), 'unchanged shell');
    writeFileSync(path.join(directory, 'report.txt'), 'unchanged shell');
    writeFileSync(path.join(directory, 'report.html'), html);
    report.stampReportInputs(directory, inputs);
    return readFileSync(path.join(directory, 'report.html'), 'utf8');
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}

test('the HTML section is byte-identical to the reporter\'s render --pinned-inputs section', () => {
  const html = stampedHtml(FOUR);
  const section = extractSection(html);
  assert.equal(section, reporterSection(FOUR));
  assert.equal(html.includes(reporterSection(FOUR)), true);
});

test('an empty pin list renders no Pinned inputs section', () => {
  const start = reportFiles({ capability: 'walk', system: { id: 'robot' }, grade: 'PASS' })['report.html'];
  const html = stampOn(start, []);
  assert.equal(extractSection(html), null);
  assert.equal(html.includes('pinned-inputs'), false);
  assert.equal(html, start);
});

test('an absent pin list leaves the HTML unchanged', () => {
  const start = reportFiles({ capability: 'walk', system: { id: 'robot' }, grade: 'PASS' })['report.html'];
  const html = stampOn(start, undefined);
  assert.equal(html, start);
  assert.equal(html.includes('pinned-inputs'), false);
});

test('hostile pin text in the stamped page matches the reporter and cannot close the section', () => {
  const html = stampedHtml(HOSTILE);
  const section = extractSection(html);
  assert.equal(section, reporterSection(HOSTILE));
  assert.equal(html.includes('<script>alert(1)</script>'), false);
  assert.equal(section.includes('never read'), false);
  assert.equal(html.split('<section id="pinned-inputs">').length - 1, 1);
});

test('the JavaScript Pinned inputs HTML renderer is gone', () => {
  const source = readFileSync(REPORT_MJS, 'utf8');
  assert.equal(Object.hasOwn(report, 'pinnedInputsHtml'), false);
  assert.equal(source.includes('pinnedInputsHtml'), false);
  assert.equal(source.includes('spliceHtml'), false);
  assert.equal(existsSync(PYTHON), true);
});
