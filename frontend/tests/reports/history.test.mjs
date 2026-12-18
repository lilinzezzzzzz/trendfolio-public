import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readArchivedReport, validateReport } from '../../scripts/reports/volume-price/validate.ts';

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
