import assert from 'node:assert/strict';
import { test } from 'node:test';

import '../../register-test-typescript.mjs';

const { buildRecentRows, buildSessionRows } =
  await import('../../../src/reports/volume-price/indicator-rows.ts');

test('滚动指标按标准窗口排序并保留扩展窗口、缺口和原始分钟', () => {
  assert.deepEqual(buildRecentRows(), []);
  const windows = {
    '90m': { status: 'partial', reason: '合成缺口' },
    '60m': { status: 'ready' },
    '15m': { status: 'ready' },
    '5m': { status: 'ready', start_minute: '09:31' },
    '30m': { status: 'ready' },
    constructor: { status: 'ready' },
  };
  const original = globalThis.structuredClone(windows);
  const rows = buildRecentRows({ windows });
  assert.deepEqual(
    rows.map((row) => row.label),
    ['5 分钟', '15 分钟', '30 分钟', '60 分钟', '90m', 'constructor'],
  );
  assert.equal(rows[0].item.start_minute, '09:31');
  assert.equal(rows[0].interval, undefined);
  assert.equal(rows[4].item.reason, '合成缺口');
  assert.deepEqual(windows, original);
});

test('日终按全天、上午、午后排列，区分首分钟开盘与午收基准，日涨跌只属于全天', () => {
  assert.deepEqual(buildSessionRows({ segments: {} }), []);
  const daily_close = { close: 1.05, previous_close: 1, return_pct: 5 };
  const rows = buildSessionRows({
    daily_close,
    segments: {
      afternoon: {
        status: 'ready',
        start_minute: '13:01',
        end_minute: '14:57',
        p0_type: 'prior_close',
        p0: 1.01,
      },
      morning: { status: 'partial', reason: '缺口', p0: 1 },
      full_day: {
        status: 'ready',
        start_minute: '09:31',
        end_minute: '14:57',
        p0_type: 'window_open',
        p0: 1.02,
      },
    },
  });
  assert.deepEqual(
    rows.map((r) => r.label),
    ['全天', '上午', '午后'],
  );
  assert.deepEqual(
    rows.map((r) => r.interval),
    ['09:30–14:57', undefined, '13:00–14:57'],
  );
  assert.deepEqual(
    rows.map((r) => r.baseline),
    ['较 09:31 首分钟开盘 1.020', undefined, '较 11:30 收价 1.010'],
  );
  assert.deepEqual(
    rows.map((r) => r.dailyClose),
    [daily_close, null, null],
  );
});
