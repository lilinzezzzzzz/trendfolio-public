import assert from 'node:assert/strict';
import { test } from 'node:test';

import '../../register-test-typescript.mjs';

const { dailyChangeRatio } = await import('../../../src/features/trends/daily/indicators.ts');
const { formatSignedPercent, formatPrice } =
  await import('../../../src/reports/volume-price/format.ts');
const { formatDailyQuantity, formatDailyPrice, forecastDirectionLabels, directionToneClass } =
  await import('../../../src/features/trends/format.ts');
const { formatSignedPercent: signedPercent, numberToneClass } =
  await import('../../../src/lib/format.ts');
const { pct, price, ratio } =
  await import('../../../src/features/trends/intraday/intraday-format.ts');

test('日涨跌幅比率只换算一次，零涨跌、首日和无效前收均保留原语义', () => {
  for (const [close, expected, label, tone] of [
    [101, 0.01, '+1.00%', 'tone-up'],
    [100, 0, '0.00%', 'tone-flat'],
    [98, -0.02, '-2.00%', 'tone-down'],
  ]) {
    const change = dailyChangeRatio(close, 100);
    assert.equal(change, expected);
    assert.equal(signedPercent(change * 100), label);
    assert.equal(numberToneClass(change), tone);
    assert.equal(formatSignedPercent(change * 100), label);
  }
  for (const value of [null, 0, -1, Infinity, NaN])
    assert.equal(dailyChangeRatio(100, value), null);
  assert.equal(dailyChangeRatio(null, 100), null);
  assert.equal(dailyChangeRatio(NaN, 100), null);
  assert.equal(signedPercent(null), '—');
  assert.equal(formatSignedPercent(null), '待核实');
});

test('日线、盘中与离线报告保持各自精度、单位和缺失值', () => {
  assert.equal(formatDailyPrice(1.2), '1.2000');
  assert.equal(formatDailyPrice(null), '样本不足');
  assert.equal(formatDailyPrice(null, '—'), '—');
  assert.equal(formatDailyQuantity(12345.678), '12,345.68');
  assert.equal(formatDailyQuantity(null), '样本不足');
  assert.equal(price(1.2), '1.200');
  assert.equal(price(0.0001), '0.00010');
  assert.equal(pct(0.001), '0.0010%');
  assert.equal(pct(1.2), '1.20%');
  assert.equal(ratio(1.2), '1.20×');
  assert.equal(ratio(null), '—');
  assert.equal(formatPrice(0.0001), '0.000');
});

test('预测方向与日线趋势状态使用各自文案，未确定方向保持中性色', () => {
  assert.deepEqual(forecastDirectionLabels, { up: '偏上行', down: '偏下行', flat: '偏平稳' });
  assert.equal(directionToneClass('up'), 'tone-up');
  assert.equal(directionToneClass('down'), 'tone-down');
  for (const key of ['flat', 'unknown', 'mixed'])
    assert.equal(directionToneClass(key), 'tone-flat');
});
