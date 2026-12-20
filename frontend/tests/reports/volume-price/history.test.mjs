import assert from 'node:assert/strict';
import { test } from 'node:test';
import { validateReport } from '../../../contracts/volume-price/validate.ts';
import { readArchivedReport } from '../../../src/reports/volume-price/read-archive.ts';

const base = {
  symbol: '588710',
  name: '合成',
  tradeDate: '2026-11-27',
  session: 'intraday',
  cutoff: '10:00',
  summary: '保留正文',
};
test('旧报告保留所有有效卡片，只在读取时忽略空区块，不改写原数据', () => {
  const metrics = Array.from({ length: 4 }, (_, i) => ({ label: '卡' + i, value: String(i) }));
  const old = {
    ...base,
    metrics,
    chart: null,
    recentWindows: null,
    sessionBreakdown: null,
    leverage: null,
    sources: null,
  };
  const original = globalThis.structuredClone(old);
  const result = readArchivedReport(old);
  assert.deepEqual(result.data.metrics, metrics);
  assert.equal(result.data.recentWindows, undefined);
  assert.equal(result.data.summary, base.summary);
  assert.ok(result.warnings.length);
  assert.deepEqual(old, original);
  assert.throws(() => validateReport({ ...base, metrics }), /metrics/);
  assert.throws(() => validateReport({ ...base, recentWindows: null }), /recentWindows/);
});
test('历史兼容仍拒绝核心错误、错误的指标和不对应的价格向量', () => {
  for (const patch of [
    { symbol: null },
    { tradeDate: '2026-02-31' },
    { metrics: [{ value: 1 }] },
    { chart: { series: ['A', 'B'], points: [{ time: '09:31', prices: [1] }] } },
  ]) {
    assert.throws(() => readArchivedReport({ ...base, recentWindows: null, ...patch }));
  }
});

test('发布和历史读取共用日期、时段、单位、读数及嵌套字段规则', () => {
  for (const [patch, path] of [
    [{ session: 'other' }, 'report.session'],
    [{ session: 'midday', cutoff: '11:29' }, 'report.cutoff'],
    [{ session: 'close', cutoff: '14:59' }, 'report.cutoff'],
    [{ tradeDate: '2026-02-29' }, 'report.tradeDate'],
    [{ highlights: [{ text: '摘要', tone: 'other' }] }, 'report.highlights[0].tone'],
    [{ chart: { series: ['ETF'], priceUnits: ['股'] } }, 'report.chart.priceUnits[0]'],
    [
      { chart: { series: ['ETF'], points: [{ time: '09:31', returns: [Infinity] }] } },
      'report.chart.points[0].returns[0]',
    ],
    [
      { recentWindows: { windows: { '5m': { tdx_ticks: { buy: { shares: '1' } } } } } },
      'report.recentWindows.windows.5m.tdx_ticks.buy.shares',
    ],
  ]) {
    const value = { ...base, ...patch };
    for (const check of [validateReport, readArchivedReport]) {
      assert.throws(
        () => check(value),
        (error) => error.message.startsWith(path + ' '),
        path,
      );
    }
  }
});

test('仅生成前允许缺少待补齐单位，历史读取容纳等宽空值和显式断线但不修改归档', () => {
  const chart = {
    series: ['ETF', '指数'],
    points: [{ time: '09:31', prices: [1, null], returns: [0, null] }],
  };
  const partial = { ...base, chart: { ...chart, priceUnits: ['元'] } };
  validateReport(partial, 'input');
  assert.throws(() => validateReport(partial), /priceUnits/);
  assert.throws(() => readArchivedReport(partial), /priceUnits/);
  const old = {
    ...base,
    chart: { ...chart, priceUnits: ['元', null] },
    extra: { note: '扩展内容' },
  };
  const original = globalThis.structuredClone(old);
  assert.throws(() => validateReport(old), /priceUnits/);
  assert.deepEqual(readArchivedReport(old).data, original);
  assert.deepEqual(old, original);
  const complete = { ...old, chart: { ...chart, priceUnits: ['元', '点'] } };
  validateReport(complete);
  assert.deepEqual(readArchivedReport(complete), { data: complete, warnings: [] });
});

test('同一来源规则在发布时拒绝，在历史读取时仅隐藏异常项', () => {
  const valid = { label: '有效', url: 'https://example.invalid/source' };
  const report = {
    ...base,
    sources: [null, valid, { label: '旧来源', url: 'http://example.invalid' }],
  };
  assert.throws(() => validateReport(report, 'input'), /report.sources\[0\]/);
  const { data, warnings } = readArchivedReport(report);
  assert.deepEqual(data.sources, [valid]);
  assert.match(warnings.join(' '), /已隐藏 2 条/);
  assert.equal(report.sources.length, 3);
});

test('多项错误时保持发布诊断顺序，历史读取仍检查核心结构', () => {
  const metrics = Array(4).fill({ label: '合成', value: '1' });
  const value = { ...base, metrics, chart: { series: [] } };
  assert.throws(() => validateReport(value), /report\.metrics/);
  assert.throws(() => readArchivedReport(value), /report\.chart\.series/);
  const chart = {
    series: ['标的'],
    priceUnits: [null],
    points: [{ time: '09:31', prices: [1, 2] }],
  };
  assert.throws(() => validateReport({ ...base, chart }), /report\.chart\.priceUnits/);
  assert.throws(() => readArchivedReport({ ...base, chart }), /report\.chart\.points\[0\].prices/);
});
