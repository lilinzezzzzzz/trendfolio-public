import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';

import { renderReportFile } from '../../../scripts/reports/volume-price/render-report.mjs';
import {
  CONTEXT_VERSION,
  createFixtureDir,
  writeJson,
  buildEvidence,
  extractEmbeddedJson,
  prepareDirs,
} from '../fixtures.mjs';

test('auto-fills recentWindows and chart for intraday and midday with supplemental merge', async (context) => {
  for (const [slot, cutoff, minutes] of [
    ['intraday', '10:15', ['09:31', '10:15']],
    ['midday', '11:30', ['09:31', '11:30']],
  ]) {
    const fixture = createFixtureDir(context);
    await prepareDirs(fixture);

    const evidence = buildEvidence({
      slot,
      cutoff,
      minutes,
      extra: {
        recent_windows: {
          half_session: 'morning',
          available_half_minutes: 45,
          windows: {
            '5m': {
              status: 'ready',
              start_minute: slot === 'intraday' ? '10:11' : '11:26',
              end_minute: cutoff,
              trend: '上涨',
            },
          },
        },
      },
    });
    writeJson(join(fixture.workDir, 'evidence.json'), evidence);
    writeJson(join(fixture.workDir, 'supplemental-evidence.json'), {
      ...evidence.binding,
      evidence_request_id: evidence.request_id,
      recent_windows: {
        '5m': {
          start_minute: slot === 'intraday' ? '10:11' : '11:26',
          end_minute: cutoff,
          order_flow: { status: 'ready', main_cny: 120000 },
          tdx_ticks: { buy_ratio_pct: 64.5, net_amount_cny: 80000 },
        },
      },
    });

    const inputPath = join(fixture.workDir, 'report.json');
    const outputPath = join(fixture.workDir, 'report.html');
    writeJson(inputPath, {
      symbol: '588710',
      name: '示例ETF',
      session: slot,
      tradeDate: '2026-11-27',
      cutoff,
      contextVersion: CONTEXT_VERSION,
    });

    await renderReportFile(inputPath, outputPath, { distDir: fixture.distDir });
    const embedded = extractEmbeddedJson(readFileSync(outputPath, 'utf8'));

    assert.equal(embedded.chart?.points?.length, 2, `${slot} should auto-fill chart`);
    assert.equal(embedded.chart?.series?.[1], '跟踪指数 000688');
    assert.equal(embedded.recentWindows?.windows?.['5m']?.order_flow?.main_cny, 120000);
    assert.equal(embedded.recentWindows?.windows?.['5m']?.tdx_ticks?.buy_ratio_pct, 64.5);
  }
});

test('auto-fills sessionBreakdown and chart for close reports', async (context) => {
  const fixture = createFixtureDir(context);
  await prepareDirs(fixture);

  const evidence = buildEvidence({
    slot: 'close',
    cutoff: '15:00',
    minutes: ['09:31', '11:30', '15:00'],
    extra: {
      session_breakdown: {
        segments: {
          full_day: { status: 'ready', start_minute: '09:31', end_minute: '14:57', trend: '上涨' },
          morning: { status: 'ready', start_minute: '09:31', end_minute: '11:30', trend: '上涨' },
          afternoon: {
            status: 'ready',
            start_minute: '13:01',
            end_minute: '14:57',
            trend: '震荡横盘',
          },
        },
      },
    },
  });
  writeJson(join(fixture.workDir, 'evidence.json'), evidence);
  writeJson(join(fixture.workDir, 'supplemental-evidence.json'), {
    ...evidence.binding,
    evidence_request_id: evidence.request_id,
    quote_snapshot: {
      status: 'ready',
      parsed: { symbol: '588710', quote_time: '20261127161500', prev_close: 1.0, price: 1.03 },
    },
    session_breakdown: {
      full_day: {
        start_minute: '09:31',
        end_minute: '14:57',
        order_flow: { status: 'ready', main_cny: -500000 },
        tdx_ticks: { buy_ratio_pct: 48.2, net_amount_cny: -220000 },
      },
    },
  });

  const inputPath = join(fixture.workDir, 'close.json');
  const outputPath = join(fixture.workDir, 'report.html');
  writeJson(inputPath, {
    symbol: '588710',
    name: '示例ETF',
    session: 'close',
    tradeDate: '2026-11-27',
    cutoff: '15:00',
    contextVersion: CONTEXT_VERSION,
  });

  await renderReportFile(inputPath, outputPath, { distDir: fixture.distDir });
  const embedded = extractEmbeddedJson(readFileSync(outputPath, 'utf8'));

  assert.equal(embedded.chart?.points?.length, 3);
  assert.equal(embedded.sessionBreakdown?.segments?.full_day?.order_flow?.main_cny, -500000);
  assert.equal(embedded.sessionBreakdown?.segments?.full_day?.tdx_ticks?.buy_ratio_pct, 48.2);
  const daily = embedded.sessionBreakdown?.daily_close;
  assert.equal(daily?.close, 1.03);
  assert.equal(daily?.close_minute, '15:00');
  assert.equal(daily?.previous_close, 1.0);
  assert.equal(daily?.previous_close_source, 'quote_snapshot.prev_close');
  assert.ok(Math.abs(daily.return_pct - 3) < 1e-9, 'daily return uses previous close as baseline');
});

test('close reports overwrite in place and ignore quote snapshots from another date', async (context) => {
  const fixture = createFixtureDir(context);
  await prepareDirs(fixture);

  const evidence = buildEvidence({
    slot: 'close',
    cutoff: '15:00',
    minutes: ['09:31', '11:30', '15:00'],
    extra: {
      session_breakdown: {
        segments: {
          full_day: { status: 'ready', start_minute: '09:31', end_minute: '14:57' },
        },
      },
    },
  });
  writeJson(join(fixture.workDir, 'evidence.json'), evidence);
  writeJson(join(fixture.workDir, 'supplemental-evidence.json'), {
    ...evidence.binding,
    evidence_request_id: evidence.request_id,
    quote_snapshot: {
      status: 'ready',
      parsed: { symbol: '588710', quote_time: '20261130100000', prev_close: 1.2, price: 1.1 },
    },
  });

  const inputPath = join(fixture.workDir, 'close.json');
  const outputPath = join(fixture.workDir, 'report.html');
  const input = {
    symbol: '588710',
    name: '示例ETF',
    session: 'close',
    tradeDate: '2026-11-27',
    cutoff: '15:00',
    contextVersion: CONTEXT_VERSION,
    summary: '第一版',
  };
  writeJson(inputPath, input);
  await renderReportFile(inputPath, outputPath, { distDir: fixture.distDir });

  const first = extractEmbeddedJson(readFileSync(outputPath, 'utf8'));
  assert.equal(first.sessionBreakdown?.daily_close?.close, 1.03);
  assert.equal(first.sessionBreakdown?.daily_close?.previous_close, null);
  assert.equal(first.sessionBreakdown?.daily_close?.return_pct, null);

  writeJson(inputPath, { ...input, summary: '第二版' });
  await renderReportFile(inputPath, outputPath, { distDir: fixture.distDir });
  assert.equal(extractEmbeddedJson(readFileSync(outputPath, 'utf8')).summary, '第二版');
  assert.deepEqual(
    readdirSync(fixture.workDir).filter((name) => name.startsWith('.report-')),
    [],
    'temporary directories are cleaned up',
  );
});

test('links shared dist assets by default, escapes title HTML, and refuses intraday overwrite', async (context) => {
  const fixture = createFixtureDir(context, {
    css: 'body { color: #111; }',
    script: 'window.__externalLoaded = true;',
  });
  await prepareDirs(fixture);

  const inputPath = join(fixture.workDir, 'input.json');
  const outputPath = join(fixture.workDir, 'report.html');
  writeJson(inputPath, {
    symbol: '588710',
    name: 'A&B <ETF>',
    session: 'intraday',
    tradeDate: '2026-11-27',
    cutoff: '10:30',
    summary: '含 </script> 与 <tag>',
  });

  await renderReportFile(inputPath, outputPath, { distDir: fixture.distDir });
  const html = readFileSync(outputPath, 'utf8');

  assert.match(html, /<title>588710 A&amp;B &lt;ETF&gt; · 量价纯指标报告<\/title>/);
  assert.match(
    html,
    /<link rel="stylesheet" href="\.\.\/dist-report\/volume-price-report\.css" \/>/,
  );
  assert.match(html, /<script src="\.\.\/dist-report\/volume-price-report\.iife\.js"/);
  assert.ok(!html.includes('window.__externalLoaded'), 'external mode should not inline JS bundle');
  assert.equal(extractEmbeddedJson(html).summary, '含 </script> 与 <tag>');

  await assert.rejects(
    () => renderReportFile(inputPath, outputPath, { distDir: fixture.distDir }),
    (error) => error?.code === 'EEXIST',
  );
});

test('inline mode embeds assets and escapes closing tags case-insensitively', async (context) => {
  const fixture = createFixtureDir(context, {
    css: '/* </STYLE> */ body { color: #111; }',
    script: 'const marker = "</SCRIPT></script>";',
  });
  await prepareDirs(fixture);

  const inputPath = join(fixture.workDir, 'input.json');
  const outputPath = join(fixture.workDir, 'report.html');
  writeJson(inputPath, {
    symbol: '588710',
    name: '示例ETF',
    session: 'intraday',
    tradeDate: '2026-11-27',
    cutoff: '10:30',
  });

  await renderReportFile(inputPath, outputPath, { distDir: fixture.distDir, inline: true });
  const html = readFileSync(outputPath, 'utf8');

  assert.ok(!html.includes('</STYLE>'), 'uppercase </STYLE> inside CSS must be escaped');
  assert.ok(!html.includes('"</SCRIPT>'), 'uppercase </SCRIPT> inside JS must be escaped');
  assert.ok(html.includes('<\\/style>'), 'escaped style marker should be present');
  assert.ok(html.includes('<\\/script><\\/script>'), 'escaped script markers should be present');
});

test('未绑定证据的手填报告也必须遵守午间与日终截止时间', async (context) => {
  const fixture = createFixtureDir(context);
  await prepareDirs(fixture);
  const input = join(fixture.workDir, 'input.json');
  const output = join(fixture.workDir, 'report.html');
  for (const [session, cutoff] of [
    ['midday', '15:00'],
    ['close', '09:31'],
  ]) {
    writeJson(input, { symbol: '588710', name: '合成', tradeDate: '2026-11-27', session, cutoff });
    await assert.rejects(renderReportFile(input, output, { distDir: fixture.distDir }), /cutoff/);
    assert.ok(!readdirSync(fixture.workDir).includes('report.html'));
  }
});
