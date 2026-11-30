// SPDX-License-Identifier: Apache-2.0
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, renameSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { ReportError, assertConfigurationSlug } from './definitions.mjs';
import { REPORT_FILES, buildRunRecord, readSummaries, writeConfiguration } from './report.mjs';

export function expectedConfigurationDir(root, id, configuration) {
  return path.join(root, 'tests/fixtures/robot/expected', id, configuration);
}

function reporterCommand() {
  const venv = fileURLToPath(new URL('../.venv/bin/livingproof-capability-report', import.meta.url));
  return existsSync(venv) ? venv : 'livingproof-capability-report';
}

function render(args, where) {
  try {
    return execFileSync(reporterCommand(), ['render', ...args], { stdio: 'pipe', encoding: 'utf8' });
  } catch (error) {
    const detail = `${error.stderr || error.stdout || error.message}`.trim();
    throw new ReportError(`${where}: the pinned reporter could not render the fixture bundle. ${detail}`);
  }
}

/**
 * A fixture commits a hand-written bundle beside its expected.json (#131). The pinned
 * reporter renders every report file from it at run time; the action renders no report (#75).
 */
export function fixtureReportFiles(expected, summary, where) {
  const bundle = path.join(expected, 'bundle.json');
  if (!existsSync(bundle)) {
    throw new ReportError(`${where}: fixture has no bundle.json, so no report can be written`);
  }
  const work = mkdtempSync(path.join(tmpdir(), 'vra-fixture-report-'));
  try {
    for (const [format, name] of [
      ['json', 'report.json'],
      ['markdown', 'report.md'],
      ['html', 'report.html'],
    ]) {
      render([bundle, '--format', format, '-o', path.join(work, name)], where);
    }
    const files = { 'report.txt': render([path.join(work, 'report.json')], where) };
    for (const name of REPORT_FILES) {
      if (name !== 'report.txt') files[name] = readFileSync(path.join(work, name), 'utf8');
    }
    const [reported] = readSummaries(JSON.parse(files['report.json']), `${where} report.json`);
    if (reported.grade !== summary.grade || reported.capability !== summary.capability) {
      throw new ReportError(`${where}: report.json does not match expected.json`);
    }
    return files;
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
}

export function runFixtureDefinition(item, { root, outputDir, env, version }) {
  for (const configuration of item.configurations ?? []) {
    assertConfigurationSlug(configuration, item.path ?? 'fixture');
  }
  const destination = path.join(outputDir, item.id);
  const staging = path.join(outputDir, `.partial-${item.id}`);
  rmSync(staging, { recursive: true, force: true });
  try {
    for (const configuration of item.configurations) {
      const expected = expectedConfigurationDir(root, item.id, configuration);
      const manifestPath = path.join(expected, 'expected.json');
      if (!existsSync(manifestPath)) {
        throw new ReportError(
          `${item.path}: fixture ${item.id}/${configuration} has no expected.json, so no report can be written`
        );
      }
      const summary = JSON.parse(readFileSync(manifestPath, 'utf8'));
      if (typeof summary.grade !== 'string' || !summary.grade) {
        throw new ReportError(`${manifestPath}: grade is missing`);
      }
      const evidence = path.join(expected, 'evidence');
      const record = buildRunRecord({ item, configuration, summary, env, version });
      writeConfiguration(path.join(staging, configuration), {
        files: fixtureReportFiles(expected, summary, `${item.path}: ${item.id}/${configuration}`),
        evidence: existsSync(evidence) ? evidence : null,
        runRecord: record,
      });
    }
    rmSync(destination, { recursive: true, force: true });
    renameSync(staging, destination);
    return destination;
  } catch (error) {
    rmSync(staging, { recursive: true, force: true });
    rmSync(destination, { recursive: true, force: true });
    throw error;
  }
}
