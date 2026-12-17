import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { cp, mkdir, symlink } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { renderReportFile } from '../../strategies/volume-price/templates/render-report.mjs';

const CONTEXT_VERSION = 'a'.repeat(64);

function createFixtureDir(
  context,
  { css = 'body { color: #000; }', script = 'window.__ok = 1;' } = {},
) {
  const dir = mkdtempSync(join(tmpdir(), 'trendfolio-report-test-'));
  context.after(() => rmSync(dir, { recursive: true, force: true }));
  const distDir = join(dir, 'dist-report');
  const workDir = join(dir, 'work');
  writeFileSync(join(dir, '.keep'), '', 'utf8');
  return { dir, distDir, workDir, css, script };
}

function writeJson(filePath, payload) {
  writeFileSync(filePath, JSON.stringify(payload, null, 2), 'utf8');
}

function buildEvidence({ slot, cutoff, minutes, extra = {} }) {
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

function extractEmbeddedJson(html) {
  const match = html.match(
    /<script type="application\/json" id="report-data">\s*([\s\S]*?)\s*<\/script>/,
  );
  assert.ok(match, 'embedded report-data script tag should exist');
  return JSON.parse(match[1]);
}

async function prepareDirs(fixture) {
  await mkdir(fixture.distDir, { recursive: true });
  await mkdir(fixture.workDir, { recursive: true });
  writeFileSync(join(fixture.distDir, 'volume-price-report.css'), fixture.css, 'utf8');
  writeFileSync(join(fixture.distDir, 'volume-price-report.iife.js'), fixture.script, 'utf8');
}

test('量价报告命令从策略目录定位默认的前端构建产物', async (context) => {
  const fixture = createFixtureDir(context);
  const project = join(fixture.dir, 'nested', 'repo');
  fixture.distDir = join(project, 'frontend', 'dist-report');
  fixture.workDir = join(project, 'work');
  await prepareDirs(fixture);
  const renderer = 'strategies/volume-price/templates/render-report.mjs';
  await cp(new URL(`../../${renderer}`, import.meta.url), join(project, renderer));
  // 用不同深度的目录别名启动，报告从实际归档位置打开时也必须能加载资源。
  const alias = join(fixture.dir, 'project');
  await symlink(project, alias, 'dir');
  writeJson(join(fixture.workDir, 'input.json'), {
    symbol: '588170',
    name: '合成测试ETF',
    session: 'midday',
    tradeDate: '2026-11-27',
    cutoff: '11:30',
  });
  const output = join(alias, 'work', 'report.html');
  execFileSync(process.execPath, [join(alias, renderer), 'input.json', output], {
    cwd: fixture.workDir,
  });
  const html = readFileSync(join(fixture.workDir, 'report.html'), 'utf8');
  assert.ok(html.includes('href="../frontend/dist-report/volume-price-report.css"'));
  assert.ok(html.includes('src="../frontend/dist-report/volume-price-report.iife.js"'));
});

test('趋势报告命令从策略目录加载共享渲染器并内联模板资源', async (context) => {
  const { dir } = createFixtureDir(context);
  const script = fileURLToPath(
    new URL('../../strategies/trend-forecast/templates/render-report.mjs', import.meta.url),
  );
  const data = {
    kind: 'review',
    symbol: '588170',
    name: '合成测试ETF',
    summary: '合成复核',
    framework: 'synthetic',
    contextVersion: CONTEXT_VERSION,
    cutoff: '2026-11-27T15:00:00+08:00',
    generatedAt: '2026-11-27T16:00:00+08:00',
    review: {
      stage: 'expiry',
      observedWindow: '合成时段',
      checks: [{ item: '合成指标', original: '持平', actual: '持平', verdict: '符合' }],
    },
  };
  writeJson(join(dir, 'input.json'), data);
  execFileSync(process.execPath, [script, 'input.json', 'report.html'], { cwd: dir });
  const html = readFileSync(join(dir, 'report.html'), 'utf8');
  assert.deepEqual(extractEmbeddedJson(html), data);
  assert.ok(html.includes('<style>') && html.includes('<script>'));
  assert.ok(!html.includes('./report.css') && !html.includes('./report.js'));
});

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
            '5m': { status: 'ready', start_minute: '10:11', end_minute: cutoff, trend: '上涨' },
          },
        },
      },
    });
    writeJson(join(fixture.workDir, 'evidence.json'), evidence);
    writeJson(join(fixture.workDir, 'supplemental-evidence.json'), {
      evidence_request_id: evidence.request_id,
      recent_windows: {
        '5m': {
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
    evidence_request_id: evidence.request_id,
    quote_snapshot: {
      status: 'ready',
      parsed: { quote_time: '20261127161500', prev_close: 1.0, price: 1.03 },
    },
    session_breakdown: {
      full_day: {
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
    evidence_request_id: evidence.request_id,
    quote_snapshot: {
      status: 'ready',
      parsed: { quote_time: '20261130100000', prev_close: 1.2, price: 1.1 },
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
