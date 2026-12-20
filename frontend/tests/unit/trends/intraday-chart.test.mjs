import assert from 'node:assert/strict';
import { test } from 'node:test';
import { priceChart } from '../../../src/features/trends/intraday/intraday-chart.ts';
import { periodChange, fmt, yi } from '../../../src/features/trends/intraday/intraday-format.ts';

test('分钟图在午休处断开，两条横轴与收价、累计均价、成交量逐点对齐', () => {
  const option = priceChart([
    { minute: '11:29', close: 1.023, vwap: 1.022986, volume_shares: 1234500 },
    { minute: '11:30', close: 1.024, vwap: 1.023, volume_shares: 0 },
    { minute: '13:01', close: null, vwap: null, volume_shares: null },
    { minute: '13:02', close: 1.012, vwap: 1.02, volume_shares: 500 },
  ]);
  const labels = ['11:29', '11:30', '午休', '13:01', '13:02'];
  assert.deepEqual(
    option.xAxis.map((axis) => axis.data),
    [labels, labels],
  );
  assert.deepEqual(
    option.series.map(({ name, data }) => [name, data]),
    [
      ['收价', [1.023, 1.024, null, null, 1.012]],
      ['累计 VWAP', [1.02299, 1.023, null, null, 1.02]],
      ['成交量（万份）', [123.45, 0, null, null, 0.05]],
    ],
  );
  assert.equal(option.tooltip.trigger, 'axis');
  assert.equal(option.series[2].xAxisIndex, 1);
  assert.equal(option.series[2].yAxisIndex, 1);
});
test('空路径和仅上午的分钟图不补出午休或午后数据', () => {
  assert.deepEqual(
    priceChart([]).series.map((s) => s.data),
    [[], [], []],
  );
  assert.deepEqual(priceChart([{ minute: '09:31' }]).xAxis[0].data, ['09:31']);
});
test('盘中涨跌基点只换算一次，保留负号、零、微量和缺失差异', () => {
  assert.equal(periodChange({ change_bp: -181.82 }), '-1.82%');
  assert.equal(periodChange({ change_bp: 800 }), '8.00%');
  assert.equal(periodChange({ change_bp: 0 }), '0.00%');
  assert.equal(periodChange({ change_bp: null }), '—');
  assert.equal(periodChange({}), '—');
  assert.equal(yi(123000000), '1.23');
  assert.equal(yi(0), '0.00');
  assert.equal(yi(null), '—');
  assert.equal(fmt(0.00001), '0.000010');
});
