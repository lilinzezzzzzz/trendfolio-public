import assert from 'node:assert/strict';
import { test } from 'node:test';

import '../../register-test-typescript.mjs';

const { formatCnySigned, formatCnyUnsigned, formatShares, formatPrice, formatSignedPercent } =
  await import('../../../src/reports/volume-price/format.ts');

test('离线报告有符号和无符号金额共用单位边界，份额和价格保留各自精度', () => {
  for (const [value, signed, unsigned] of [
    [0, '0 元', '0 元'],
    [9999, '+9999 元', '9999 元'],
    [-10000, '-1 万', '1 万'],
    [15500, '+2 万', '2 万'],
    [1e8, '+1.00 亿', '1.00 亿'],
    [-123456789, '-1.23 亿', '1.23 亿'],
  ]) {
    assert.equal(formatCnySigned(value), signed);
    assert.equal(formatCnyUnsigned(value), unsigned);
  }
  for (const value of [null, undefined, NaN, Infinity]) {
    for (const format of [
      formatCnySigned,
      formatCnyUnsigned,
      formatSignedPercent,
      formatPrice,
      formatShares,
    ])
      assert.equal(format(value), '待核实');
  }
  assert.equal(formatShares(15000), '1.5 万份');
  assert.equal(formatPrice(1.5), '1.500');
});
