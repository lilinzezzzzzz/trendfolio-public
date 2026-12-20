import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { mkdir } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { reportArtifacts } from '../../scripts/reports/volume-price/artifacts.ts';

export const CONTEXT_VERSION = 'a'.repeat(64);

export function createFixtureDir(
  context,
  { css = 'body { color: #000; }', script = 'window.__ok = 1;' } = {},
) {
  const dir = mkdtempSync(join(tmpdir(), 'trendfolio-report-test-'));
  context.after(() => rmSync(dir, { recursive: true, force: true }));
  const distDir = join(dir, reportArtifacts.directory);
  const workDir = join(dir, 'work');
  writeFileSync(join(dir, '.keep'), '', 'utf8');
  return { dir, distDir, workDir, css, script };
}

export function writeJson(filePath, payload) {
  writeFileSync(filePath, JSON.stringify(payload, null, 2), 'utf8');
}

export function buildEvidence({ slot, cutoff, minutes, extra = {} }) {
  const bars = Object.fromEntries(
    minutes.map((minute, index) => [
      minute,
      {
        open: 1 + index * 0.01,
        close: 1 + (index + 1) * 0.01,
        high: 1 + (index + 1) * 0.01,
        low: 1 + index * 0.01,
      },
    ]),
  );
  const compBars = Object.fromEntries(
    minutes.map((minute, index) => [
      minute,
      {
        open: 100 + index,
        close: 100 + index + 0.5,
      },
    ]),
  );
  return {
    request_id: `req-${slot}-${cutoff}`,
    binding: {
      symbol: '588710',
      trade_date: '2026-11-27',
      slot,
      cutoff: `2026-11-27T${cutoff}:00+08:00`,
      context_version: CONTEXT_VERSION,
    },
    expected_minutes: minutes,
    target: { sessions: { '2026-11-27': bars } },
    comparison: { kind: 'index', secid: '1.000688', prices: compBars },
    aligned: minutes.map((minute) => ({
      minute_end: minute,
      etf: bars[minute].close,
      comparison: compBars[minute].close,
      etf_return_pct: Number(((bars[minute].close / bars[minutes[0]].open - 1) * 100).toFixed(4)),
      comparison_return_pct: Number(
        ((compBars[minute].close / compBars[minutes[0]].open - 1) * 100).toFixed(4),
      ),
    })),
    ...extra,
  };
}

export function extractEmbeddedJson(html) {
  const match = html.match(
    /<script type="application\/json" id="report-data">\s*([\s\S]*?)\s*<\/script>/,
  );
  assert.ok(match, 'embedded report-data script tag should exist');
  return JSON.parse(match[1]);
}

export async function prepareDirs(fixture) {
  await mkdir(fixture.distDir, { recursive: true });
  await mkdir(fixture.workDir, { recursive: true });
  writeFileSync(join(fixture.distDir, reportArtifacts.stylesheet), fixture.css, 'utf8');
  writeFileSync(join(fixture.distDir, reportArtifacts.script), fixture.script, 'utf8');
}
