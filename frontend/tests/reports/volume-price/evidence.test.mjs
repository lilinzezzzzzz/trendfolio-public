import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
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

test('凭匹配主证据补齐尾部单位，保留已填价格和收益率', async (context) => {
  const evidence = intradayEvidence();
  const points = [{ time: '09:31', prices: [2, 101], returns: [0, 1] }];
  const chart = { series: ['588710 示例', '000688 指数'], priceUnits: ['元'], points };
  const result = await renderWithEvidence(context, evidence, { input: { chart } });
  assert.deepEqual(result.chart, { ...chart, priceUnits: ['元', '点'] });
  const reversed = {
    series: ['000688 指数', '588710 示例'],
    priceUnits: ['点'],
    points: [{ time: '09:31' }],
  };
  const other = await renderWithEvidence(context, evidence, { input: { chart: reversed } });
  assert.deepEqual(other.chart.priceUnits, ['点', '元']);
  assert.deepEqual(other.chart.points[0].prices, [100.5, 1.01]);
  evidence.comparison.kind = 'peer_etf';
  const peer = await renderWithEvidence(context, evidence, {
    input: { chart: { ...chart, series: ['588710', '000688'] } },
  });
  assert.deepEqual(peer.chart.priceUnits, ['元', '元']);
});

test('单位不能根据序列位置、含糊代码、未知对照类型或失配证据猜测', async (context) => {
  const evidence = intradayEvidence();
  const chart = {
    series: ['588710', '000688'],
    priceUnits: ['元'],
    points: [{ time: '09:31', returns: [0, 1] }],
  };
  for (const [main, patch] of [
    [evidence, { series: ['588710', '指数'] }],
    [evidence, { series: ['588710', '000688 588710'] }],
    [evidence, { series: ['588710', '588710'] }],
    [evidence, { priceUnits: ['点'] }],
    [evidence, { priceUnits: ['元', '点', '元'] }],
    [evidence, { priceUnits: ['元', null], series: ['588710', '其他'] }],
    [{ ...evidence, comparison: null }, {}],
    [{ ...evidence, comparison: { ...evidence.comparison, kind: 'unknown' } }, {}],
    [{ ...evidence, binding: { ...evidence.binding, symbol: '000001' } }, {}],
  ])
    await assert.rejects(
      renderWithEvidence(context, main, { input: { chart: { ...chart, ...patch } } }),
      /priceUnits/,
    );
});
