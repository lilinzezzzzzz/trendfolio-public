import assert from 'node:assert/strict';
import { test } from 'node:test';
import { RANGE_PRESETS, dailyRange } from '../../../src/features/trends/daily/daily-chart-range.ts';

test('日线预设以最后一条为终点，包含首尾两个交易日', () => {
  assert.deepEqual(
    RANGE_PRESETS.map((p) => [p.key, dailyRange(300, p)]),
    [
      ['1m', { startValue: 278, endValue: 299 }],
      ['3m', { startValue: 234, endValue: 299 }],
      ['6m', { startValue: 168, endValue: 299 }],
      ['1y', { startValue: 50, endValue: 299 }],
      ['all', { startValue: 0, endValue: 299 }],
    ],
  );
});
test('空行情不缩放，单日与不足窗口的行情使用全部已有数据', () => {
  for (const preset of RANGE_PRESETS) {
    assert.equal(dailyRange(0, preset), null);
    assert.deepEqual(dailyRange(1, preset), { startValue: 0, endValue: 0 });
    assert.deepEqual(dailyRange(21, preset), { startValue: 0, endValue: 20 });
  }
});
