// SPDX-License-Identifier: Apache-2.0
// #75: the action renders no report. Fixture runs render their bundle with the reporter (#131).
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import * as report from '../src/report.mjs';

test('report.mjs no longer exports a stub renderer', () => {
  assert.equal(report.renderReport, undefined);
  const source = readFileSync(new URL('../src/report.mjs', import.meta.url), 'utf8');
  assert.doesNotMatch(source, /renderReport/);
  assert.doesNotMatch(source, /<!DOCTYPE html>/);
});

test('fixture runs take their report files from the reporter, not from a renderer', () => {
  const fixture = readFileSync(new URL('../src/fixture.mjs', import.meta.url), 'utf8');
  assert.doesNotMatch(fixture, /renderReport/);
  assert.doesNotMatch(fixture, /<!DOCTYPE html>/);
  for (const id of ['fixture-hallway', 'fixture-scenario']) {
    const url = new URL(`../tests/fixtures/robot/expected/${id}/stock/bundle.json`, import.meta.url);
    assert.equal(JSON.parse(readFileSync(url, 'utf8')).schema_version, '1.1.0', id);
  }
});
