import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { cp, mkdir, symlink } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { renderReportFile as renderTrend } from './reports/trend-forecast/render-report.mjs';
import { applyEvidence } from './reports/volume-price/evidence.mjs';
import { publishClose } from './reports/volume-price/publish-close.mjs';
import { renderReportFile } from './reports/volume-price/render-report.mjs';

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

async function reportProject(context) {
  const fixture = createFixtureDir(context);
  const project = join(fixture.dir, 'nested', 'repo');
  fixture.distDir = join(project, 'frontend', 'dist-report');
  fixture.workDir = join(project, 'work');
  await prepareDirs(fixture);
  await cp(new URL('./reports/', import.meta.url), join(project, 'frontend/scripts/reports'), {
    recursive: true,
  });
  return {
    ...fixture,
    project,
    renderer: 'frontend/scripts/reports/volume-price/render-report.mjs',
  };
}

test('量价报告命令从前端脚本目录定位默认构建产物', async (context) => {
  const fixture = await reportProject(context);
  const { project, renderer } = fixture;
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

async function closeReportProject(context) {
  const fixture = await reportProject(context);
  await symlink(
    fileURLToPath(new URL('../../backend/', import.meta.url)),
    join(fixture.project, 'backend'),
    'dir',
  );
  return fixture;
}

test('日终入口切换到后端目录前固定外部工作目录的相对路径', async (context) => {
  const { project, renderer, workDir } = await closeReportProject(context);
  const archive = join(workDir, '日终 报告');
  await mkdir(archive);
  const evidence = buildEvidence({
    slot: 'close',
    cutoff: '15:00',
    minutes: ['09:31', '14:57', '15:00'],
  });
  writeJson(join(archive, 'evidence.json'), evidence);
  writeJson(join(workDir, 'input.json'), {
    symbol: evidence.binding.symbol,
    name: '合成测试ETF',
    session: 'close',
    tradeDate: evidence.binding.trade_date,
    cutoff: '15:00',
    contextVersion: CONTEXT_VERSION,
    evidenceRequestId: evidence.request_id,
  });
  execFileSync(process.execPath, [join(project, renderer), 'input.json', '日终 报告/report.html'], {
    cwd: workDir,
  });
  const report = extractEmbeddedJson(readFileSync(join(archive, 'report.html'), 'utf8'));
  const snapshot = join(archive, 'evidence', report.evidenceSnapshot, 'evidence.json');
  assert.deepEqual(readFileSync(snapshot), readFileSync(join(archive, 'evidence.json')));
});

test('符号链接后的 .. 按真实父目录读取证据、加锁和替换日终报告', async (context) => {
  const { project, renderer, workDir } = await closeReportProject(context);
  const archive = join(workDir, '真实 归档');
  await mkdir(join(archive, 'nested'), { recursive: true });
  await symlink(join(archive, 'nested'), join(workDir, 'alias'), 'dir');
  const evidence = buildEvidence({
    slot: 'close',
    cutoff: '15:00',
    minutes: ['09:31', '14:57', '15:00'],
  });
  for (const [directory, id] of [
    [workDir, 'other'],
    [archive, 'target'],
  ]) {
    writeJson(join(directory, 'evidence.json'), { ...evidence, request_id: id });
    writeFileSync(join(directory, 'report.html'), id);
  }
  writeJson(join(workDir, 'input.json'), {
    symbol: evidence.binding.symbol,
    name: '合成测试ETF',
    session: 'close',
    tradeDate: evidence.binding.trade_date,
    cutoff: '15:00',
    contextVersion: CONTEXT_VERSION,
  });
  const untouched = readdirSync(workDir).sort();
  // 必须原样传递 ..，测试本身不能先用 path.join 折叠路径。
  for (const args of [[], ['--inline']]) {
    execFileSync(
      process.execPath,
      [join(project, renderer), ...args, 'input.json', 'alias/../report.html'],
      {
        cwd: workDir,
      },
    );
    assert.equal(readFileSync(join(workDir, 'report.html'), 'utf8'), 'other');
    assert.deepEqual(readdirSync(workDir).sort(), untouched);
    const html = readFileSync(join(archive, 'report.html'), 'utf8');
    const report = extractEmbeddedJson(html);
    assert.equal(report.evidenceRequestId, 'target');
    assert.ok(readdirSync(archive).includes('.archive.lock'));
    const copy = join(archive, 'evidence', report.evidenceSnapshot, 'evidence.json');
    assert.deepEqual(readFileSync(copy), readFileSync(join(archive, 'evidence.json')));
    if (args.length === 0) {
      assert.ok(html.includes('href="../../frontend/dist-report/volume-price-report.css"'));
      assert.ok(html.includes('src="../../frontend/dist-report/volume-price-report.iife.js"'));
    } else {
      assert.ok(html.includes('window.__ok = 1;'));
    }
  }
});

test('趋势报告命令从前端源码目录内联模板资源', async (context) => {
  const { dir } = createFixtureDir(context);
  const script = fileURLToPath(
    new URL('./reports/trend-forecast/render-report.mjs', import.meta.url),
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

async function renderWithEvidence(context, evidence, { input, supplemental } = {}) {
  const fixture = createFixtureDir(context);
  await prepareDirs(fixture);
  const { workDir, distDir } = fixture;
  writeJson(join(workDir, 'evidence.json'), evidence);
  if (supplemental) writeJson(join(workDir, 'supplemental-evidence.json'), supplemental);
  const inputPath = join(workDir, 'input.json');
  const outputPath = join(workDir, 'report.html');
  writeJson(inputPath, {
    symbol: '588710',
    name: '合成测试ETF',
    tradeDate: '2026-11-27',
    session: 'intraday',
    cutoff: '10:00',
    contextVersion: CONTEXT_VERSION,
    ...input,
  });
  await renderReportFile(inputPath, outputPath, { distDir });
  return extractEmbeddedJson(readFileSync(outputPath, 'utf8'));
}

function intradayEvidence() {
  return buildEvidence({
    slot: 'intraday',
    cutoff: '10:00',
    minutes: ['09:31', '09:55', '10:00'],
    extra: {
      recent_windows: {
        windows: {
          '5m': { status: 'ready', start_minute: '09:56', end_minute: '10:00' },
          '15m': { status: 'ready', start_minute: '09:46', end_minute: '10:00' },
        },
      },
    },
  });
}

test('10:00 盘中报告不从 11:30 午间证据补入已有图表的价格', async (context) => {
  const evidence = buildEvidence({
    slot: 'midday',
    cutoff: '11:30',
    minutes: ['09:31', '09:55', '11:30'],
    extra: { recent_windows: { windows: {} } },
  });
  const chart = { series: ['588710 示例'], points: [{ time: '09:55', returns: [0] }] };
  const result = await renderWithEvidence(context, evidence, { input: { chart } });
  assert.deepEqual(result.chart, chart);
  assert.equal(result.recentWindows, undefined);
  assert.equal(result.evidenceMatched, false);
  assert.match(result.gaps[0], /主证据/);
});

test('同一上下文和截止的不同主请求不能复用已指定的证据链接', async (context) => {
  const evidence = intradayEvidence();
  const first = await renderWithEvidence(context, evidence);
  assert.equal(first.evidenceMatched, true);
  assert.equal(first.evidenceRequestId, evidence.request_id);
  await assert.rejects(
    renderWithEvidence(
      context,
      { ...evidence, request_id: 'new' },
      {
        input: { evidenceRequestId: first.evidenceRequestId, evidenceMatched: true },
      },
    ),
    /主证据/,
  );
});

test('主证据任何绑定项不匹配都跳过自动补齐，保留手填字段', async (context) => {
  for (const patch of [
    { symbol: '588170' },
    { trade_date: '2026-11-26' },
    { context_version: 'b'.repeat(64) },
    { slot: 'midday' },
    { cutoff: '2026-11-27T10:01:00+08:00' },
    { cutoff: '2026-11-26T10:00:00+08:00' },
    { cutoff: '2026-11-27T10:00:00+00:00' },
  ]) {
    const evidence = intradayEvidence();
    Object.assign(evidence.binding, patch);
    const result = await renderWithEvidence(context, evidence, { input: { summary: '原摘要' } });
    assert.equal(result.summary, '原摘要');
    assert.equal(result.chart, undefined);
    assert.equal(result.recentWindows, undefined);
    assert.match(result.gaps[0], /主证据/);
  }
  const evidence = intradayEvidence();
  evidence.expected_minutes.push('10:01');
  assert.equal((await renderWithEvidence(context, evidence)).recentWindows, undefined);
});

test('有效证据只给本次预期分钟补价格，保留手填读数和窗口', async (context) => {
  const evidence = intradayEvidence();
  evidence.target.sessions['2026-11-27']['10:01'] = { close: 9 };
  const chart = {
    series: ['588710 示例'],
    points: [{ time: '09:55' }, { time: '10:00', prices: [8] }, { time: '10:01' }],
  };
  const recentWindows = { windows: {} };
  const result = await renderWithEvidence(context, evidence, { input: { chart, recentWindows } });
  assert.deepEqual(result.recentWindows, recentWindows);
  assert.deepEqual(
    result.chart.points.map((point) => point.prices),
    [[1.02], [8], undefined],
  );
});

test('补充附件核对主请求与时点，分段起止不符时仅跳过对应窗口', async (context) => {
  const evidence = intradayEvidence();
  const supplemental = {
    ...evidence.binding,
    evidence_request_id: evidence.request_id,
    recent_windows: {
      '5m': { start_minute: '09:56', end_minute: '10:00', tdx_ticks: { net_amount_cny: 50 } },
      '15m': { start_minute: '09:45', end_minute: '09:59', tdx_ticks: { net_amount_cny: 90 } },
    },
  };
  const valid = await renderWithEvidence(context, evidence, { supplemental });
  assert.equal(valid.recentWindows.windows['5m'].tdx_ticks.net_amount_cny, 50);
  assert.equal(valid.recentWindows.windows['15m'].tdx_ticks, undefined);
  assert.match(valid.gaps[0], /15m/);

  for (const patch of [
    { evidence_request_id: 'other' },
    { slot: 'close' },
    { cutoff: '2026-11-27T10:05:00+08:00' },
    { context_version: undefined },
    { symbol: '588170' },
    { trade_date: '2026-11-26' },
  ]) {
    const result = await renderWithEvidence(context, evidence, {
      supplemental: { ...supplemental, ...patch },
    });
    assert.deepEqual(result.recentWindows, evidence.recent_windows);
    assert.equal(result.chart.points.length, 3);
    assert.match(result.gaps[0], /补充附件/);
  }
});

test('日终分段不复用错误截止的主证据，异标的报价不能提供昨收', async (context) => {
  const evidence = buildEvidence({
    slot: 'close',
    cutoff: '15:00',
    minutes: ['09:31', '14:57', '15:00'],
    extra: { session_breakdown: { segments: {} } },
  });
  const input = { session: 'close', cutoff: '15:00' };
  const supplemental = {
    ...evidence.binding,
    evidence_request_id: evidence.request_id,
    quote_snapshot: {
      status: 'ready',
      parsed: { symbol: '588170', quote_time: '20261127160000', prev_close: 8 },
    },
  };
  const result = await renderWithEvidence(context, evidence, { input, supplemental });
  assert.equal(result.sessionBreakdown.daily_close.close, 1.03);
  assert.equal(result.sessionBreakdown.daily_close.previous_close, null);
  evidence.binding.cutoff = '2026-11-27T14:57:00+08:00';
  const mismatched = await renderWithEvidence(context, evidence, { input, supplemental });
  assert.equal(mismatched.sessionBreakdown, undefined);
  assert.equal(mismatched.chart, undefined);
});

test('禁止备选时，缺少对齐的跟踪指数只保留标的单线', async (context) => {
  const evidence = intradayEvidence();
  evidence.comparison_policy = { allow_peer_fallback: false, index_secid: '1.000688' };
  const matched = await renderWithEvidence(context, evidence);
  assert.equal(matched.chart.series.length, 2);
  evidence.comparison = null;
  const result = await renderWithEvidence(context, evidence, { input: { chart: matched.chart } });
  assert.deepEqual(result.chart.series, ['588710 合成测试ETF']);
  assert.match(result.gaps[0], /000688/);
});

test('趋势预测报告内联日线图表与情景，转义脚本结束符并拒绝覆盖归档', async (context) => {
  const { dir } = createFixtureDir(context);
  const scenario = {
    observation: '走势',
    conditions: '条件',
    invalidation: '失效',
    checkAt: '收盘',
  };
  const data = {
    kind: 'forecast',
    symbol: '588170',
    name: '合成测试ETF',
    summary: '输入含 </script><script>alert(1)</script>',
    framework: 'synthetic',
    contextVersion: CONTEXT_VERSION,
    cutoff: '2026-11-27T15:00:00+08:00',
    generatedAt: '2026-11-27T16:00:00+08:00',
    forecast: {
      window: '合成期限',
      checkAt: '到期收盘',
      criterion: '相对基准',
      scenarios: { base: scenario, improved: scenario, worse: scenario },
      dailyChart: {
        caption: '合成样本',
        points: [
          { date: '2026-11-26', close: 1 },
          { date: '2026-11-27', close: 1.05 },
        ],
      },
    },
  };
  const input = join(dir, 'forecast.json');
  const output = join(dir, 'forecast.html');
  writeJson(input, data);
  await renderTrend(input, output);
  const html = readFileSync(output, 'utf8');
  assert.deepEqual(extractEmbeddedJson(html), data);
  assert.ok(!html.includes('<script>alert(1)'));
  assert.ok(!html.includes('./report.css') && !html.includes('./report.js'));
  writeJson(input, { ...data, summary: '另一个版本' });
  await assert.rejects(renderTrend(input, output), { code: 'EEXIST' });
  assert.equal(readFileSync(output, 'utf8'), html);
  assert.equal(
    readdirSync(dir).some((file) => file.startsWith('.report-')),
    false,
  );
});

async function closeArchive(context) {
  const fixture = createFixtureDir(context);
  await prepareDirs(fixture);
  const { workDir, distDir } = fixture;
  const input = join(workDir, 'input.json');
  const output = join(workDir, 'report.html');
  const main = join(workDir, 'evidence.json');
  const supplement = join(workDir, 'supplemental-evidence.json');
  const data = {
    symbol: '588710',
    name: '合成ETF',
    tradeDate: '2026-11-27',
    session: 'close',
    cutoff: '15:00',
    contextVersion: CONTEXT_VERSION,
  };
  function refresh(id) {
    const evidence = buildEvidence({
      slot: 'close',
      cutoff: '15:00',
      minutes: ['09:31', '14:57', '15:00'],
      extra: { request_id: id, session_breakdown: { segments: {} } },
    });
    writeJson(main, evidence);
    writeJson(supplement, {
      ...evidence.binding,
      evidence_request_id: id,
      quote_snapshot: {
        status: 'ready',
        parsed: { symbol: data.symbol, quote_time: '20261127160000', prev_close: 1 },
      },
    });
    writeJson(input, { ...data, evidenceRequestId: id, summary: id });
  }
  refresh('first');
  return {
    workDir,
    distDir,
    input,
    output,
    main,
    supplement,
    data,
    refresh,
    render: () => renderReportFile(input, output, { distDir }),
  };
}

test('日终重采后，旧报告引用的主证据与补充附件仍为原始字节', async (context) => {
  const fixture = await closeArchive(context);
  const { workDir, main, supplement, output } = fixture;
  const originals = [main, supplement].map((path) => readFileSync(path));
  await fixture.render();
  const first = extractEmbeddedJson(readFileSync(output, 'utf8'));
  fixture.refresh('second');
  assert.match(first.evidenceSnapshot, /^[a-f0-9]{64}$/);
  const snapshots = join(workDir, 'evidence', first.evidenceSnapshot);
  assert.deepEqual(readFileSync(join(snapshots, 'evidence.json')), originals[0]);
  assert.deepEqual(readFileSync(join(snapshots, 'supplemental-evidence.json')), originals[1]);
  await fixture.render();
  const second = extractEmbeddedJson(readFileSync(output, 'utf8'));
  assert.notEqual(second.evidenceSnapshot, first.evidenceSnapshot);
  assert.deepEqual(readFileSync(join(snapshots, 'evidence.json')), originals[0]);
});

test('日终发布只解析父目录，替换报告链接时不改写链接指向的文件', async (context) => {
  const fixture = await closeArchive(context);
  const other = join(fixture.workDir, 'other.html');
  writeFileSync(other, 'keep');
  await symlink(other, fixture.output);
  await fixture.render();
  assert.equal(readFileSync(other, 'utf8'), 'keep');
  const report = extractEmbeddedJson(readFileSync(fixture.output, 'utf8'));
  assert.equal(report.evidenceRequestId, 'first');
});

test('输出路径缺少文件名时，不进入证据读取和发布流程', async (context) => {
  const fixture = await closeArchive(context);
  writeFileSync(fixture.main, 'invalid JSON');
  for (const suffix of ['/', '/.', '/..']) {
    await assert.rejects(
      renderReportFile(fixture.input, fixture.workDir + suffix, { distDir: fixture.distDir }),
      /报告文件名/,
    );
  }
});

test('过期或缺失的指定请求不能替换新日终报告，CLI 返回失败', async (context) => {
  const fixture = await closeArchive(context);
  const stale = readFileSync(fixture.input);
  fixture.refresh('second');
  await fixture.render();
  const current = readFileSync(fixture.output);
  writeFileSync(fixture.input, stale);
  await assert.rejects(fixture.render(), /主证据/);
  assert.deepEqual(readFileSync(fixture.output), current);
  rmSync(fixture.main);
  const cli = fileURLToPath(new URL('./reports/volume-price/render-report.mjs', import.meta.url));
  assert.throws(
    () => execFileSync(process.execPath, [cli, fixture.input, fixture.output], { stdio: 'pipe' }),
    (error) => error.status === 1 && error.stderr.toString().includes('未找到指定请求的主证据'),
  );
  assert.deepEqual(readFileSync(fixture.output), current);
});

test('日终渲染后至发布前主证据变化、附件变化或晚到均拒绝替换', async (context) => {
  const fixture = await closeArchive(context);
  await fixture.render();
  const current = readFileSync(fixture.output);
  const temporary = join(fixture.workDir, 'staging.html');
  writeFileSync(temporary, 'outdated');
  for (const change of ['main', 'extra', 'late']) {
    fixture.refresh('first');
    if (change === 'late') rmSync(fixture.supplement);
    const publication = await applyEvidence({ ...fixture.data }, fixture.workDir);
    if (change === 'main') fixture.refresh('second');
    else writeJson(fixture.supplement, { evidence_request_id: 'first', changed: true });
    await assert.rejects(publishClose(temporary, fixture.output, publication), /渲染期间/);
    assert.deepEqual(readFileSync(fixture.output), current);
  }
});

test('同请求补采后保留两份证据快照，已有副本损坏时不覆盖报告', async (context) => {
  const fixture = await closeArchive(context);
  const initial = await fixture.render();
  const oldDir = join(fixture.workDir, 'evidence', initial.evidenceSnapshot);
  const original = readFileSync(join(oldDir, 'supplemental-evidence.json'));
  const supplement = JSON.parse(original);
  supplement.quote_snapshot.parsed.prev_close = 2;
  writeJson(fixture.supplement, supplement);
  const updated = await fixture.render();
  assert.notEqual(updated.evidenceSnapshot, initial.evidenceSnapshot);
  assert.deepEqual(readFileSync(join(oldDir, 'supplemental-evidence.json')), original);
  const current = readFileSync(fixture.output);
  const copy = join(fixture.workDir, 'evidence', updated.evidenceSnapshot, 'evidence.json');
  writeFileSync(copy, 'corrupt');
  await assert.rejects(fixture.render(), /副本校验失败/);
  assert.equal(readFileSync(copy, 'utf8'), 'corrupt');
  assert.deepEqual(readFileSync(fixture.output), current);
  assert.equal(
    readdirSync(fixture.workDir).some((name) => name.startsWith('.report-')),
    false,
  );
});

test('错绑的日终附件不进入报告副本，无绑定的手填报告不能覆盖归档', async (context) => {
  const fixture = await closeArchive(context);
  writeJson(fixture.supplement, { evidence_request_id: 'other' });
  const data = await fixture.render();
  assert.equal(data.hasSupplementalSnapshot, false);
  assert.deepEqual(readdirSync(join(fixture.workDir, 'evidence', data.evidenceSnapshot)), [
    'evidence.json',
  ]);
  const current = readFileSync(fixture.output);
  writeJson(fixture.input, {
    ...fixture.data,
    contextVersion: undefined,
    evidenceMatched: true,
    evidenceSnapshot: 'fake',
  });
  await assert.rejects(fixture.render(), { code: 'EEXIST' });
  assert.deepEqual(readFileSync(fixture.output), current);
  const manual = await renderReportFile(fixture.input, join(fixture.workDir, 'manual.html'), {
    distDir: fixture.distDir,
  });
  assert.equal(manual.evidenceMatched, false);
  assert.equal(manual.evidenceSnapshot, undefined);
});

test('量价输入结构错误时不生成 HTML，也不替换已匹配主证据的日终报告', async (context) => {
  const fixture = await closeArchive(context);
  await fixture.render();
  const original = readFileSync(fixture.output);
  const fresh = join(fixture.workDir, 'new.html');
  fixture.refresh('second');
  const valid = JSON.parse(readFileSync(fixture.input, 'utf8'));
  for (const [patch, field] of [
    [{ metrics: Array(4).fill({ label: '指标', value: '1' }) }, 'metrics'],
    [{ chart: { series: [] } }, 'chart.series'],
    [{ chart: { series: ['ETF', '指数', '第三条'] } }, 'chart.series'],
    [{ chart: { series: ['ETF', '指数'], priceUnits: ['元'] } }, 'chart.priceUnits'],
    [{ chart: { series: ['ETF'], priceUnits: ['股'] } }, 'chart.priceUnits'],
    [
      { chart: { series: ['ETF', '指数'], points: [{ time: '09:31', prices: [1] }] } },
      'points[0].prices',
    ],
    [
      { chart: { series: ['ETF'], points: [{ time: '09:31', returns: [0, 1] }] } },
      'points[0].returns',
    ],
    [{ chart: { points: [{ time: '09:31', returns: [0] }] } }, 'chart.series'],
    [{ sources: {} }, 'sources'],
    [{ sources: [null] }, 'sources[0]'],
    [{ sources: [{ label: '来源', url: 'javascript:alert(1)' }] }, 'sources[0].url'],
    [{ highlights: [null] }, 'highlights[0]'],
    [{ highlights: [{ text: {} }] }, 'highlights[0].text'],
    [{ metrics: {} }, 'metrics'],
    [{ metrics: [{ label: '价格', value: [] }] }, 'metrics[0].value'],
    [{ gaps: '缺口' }, 'gaps'],
    [{ summary: {} }, 'summary'],
    [{ leverage: { 融资: { judgment: {} } } }, 'leverage.融资.judgment'],
    [{ recentWindows: { windows: { '5m': { local_window: 5 } } } }, 'windows.5m.local_window'],
    [{ sessionBreakdown: { segments: [] } }, 'sessionBreakdown.segments'],
    [{ chart: { series: ['合成'], points: [null] } }, 'chart.points[0]'],
    [{ chart: { series: ['合成'], points: [{ time: '09:31', returns: ['1'] }] } }, 'returns[0]'],
  ]) {
    writeJson(fixture.input, { ...valid, ...patch });
    const invalid = (error) => error.message.includes(field);
    await assert.rejects(
      renderReportFile(fixture.input, fresh, { distDir: fixture.distDir }),
      invalid,
    );
    assert.ok(!readdirSync(fixture.workDir).includes('new.html'));
    await assert.rejects(fixture.render(), invalid);
    assert.deepEqual(readFileSync(fixture.output), original);
  }
  assert.equal(readdirSync(join(fixture.workDir, 'evidence')).length, 1);
});

test('补齐后再校验主证据和附件，不发布损坏的日终数据', async (context) => {
  const fixture = await closeArchive(context);
  await fixture.render();
  const original = readFileSync(fixture.output);
  fixture.refresh('second');
  const main = JSON.parse(readFileSync(fixture.main, 'utf8'));
  const bounds = { start_minute: '09:31', end_minute: '14:57' };
  const segment = { status: 'ready', ...bounds, previous_session: {} };
  main.session_breakdown.segments.full_day = segment;
  writeJson(fixture.main, main);
  await assert.rejects(fixture.render(), /segments\.full_day\.previous_session/);
  assert.deepEqual(readFileSync(fixture.output), original);
  segment.previous_session = null;
  writeJson(fixture.main, main);
  const extra = JSON.parse(readFileSync(fixture.supplement, 'utf8'));
  extra.session_breakdown = { full_day: { ...bounds, tdx_ticks: { buy: { amount_cny: 'bad' } } } };
  writeJson(fixture.supplement, extra);
  await assert.rejects(fixture.render(), /tdx_ticks\.buy\.amount_cny/);
  assert.deepEqual(readFileSync(fixture.output), original);
  assert.equal(readdirSync(join(fixture.workDir, 'evidence')).length, 1);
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

test('双线图保留显式缺口，未填的单位和价格仍可由主证据补齐', async (context) => {
  const chart = {
    series: ['588710 示例', '000688 指数'],
    points: [
      { time: '09:31', returns: [0, null] },
      { time: '10:00', prices: [null, 110], returns: [1, 2] },
    ],
  };
  const data = await renderWithEvidence(context, intradayEvidence(), { input: { chart } });
  assert.deepEqual(data.chart.priceUnits, ['元', '点']);
  assert.deepEqual(data.chart.points[0].prices, [1.01, 100.5]);
  assert.deepEqual(data.chart.points[0].returns, [0, null]);
  assert.deepEqual(data.chart.points[1].prices, [null, 110]);
});
