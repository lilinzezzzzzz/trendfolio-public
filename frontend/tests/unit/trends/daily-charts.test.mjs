import assert from 'node:assert/strict';
import { test } from 'node:test';

import '../../register-test-typescript.mjs';

const { createPriceChartOptions, createVolumeChartOptions } =
  await import('../../../src/features/trends/daily/chart-options.ts');
const { getMovingAverageLines } = await import('../../../src/features/trends/daily/indicators.ts');
const bars = [
  {
    trade_date: '2026-11-26',
    open: '1.9',
    close: '2',
    low: '1.8',
    high: '2.1',
    volume: '700',
    ma5: null,
    strategy_fast_ma: null,
  },
  {
    trade_date: 'A & <b>"B"</b>',
    open: '2.2',
    close: '2.1',
    low: '1.9',
    high: '2.3',
    volume: '12345',
    ma5: 2.01,
    strategy_fast_ma: 2.08,
    volume_mean20_prior: 10000,
  },
];

test('固定均线和策略均线按窗口去重，图表使用后端原值并保留缺口', () => {
  const standard = getMovingAverageLines({ fast_ma_window: 10, slow_ma_window: 60 });
  assert.deepEqual(
    standard.map((line) => line.label),
    ['MA5', 'MA10', 'MA20', 'MA30', 'MA60'],
  );
  const mixed = getMovingAverageLines({ fast_ma_window: 7, slow_ma_window: 30 });
  assert.deepEqual(
    mixed.map((line) => line.key),
    ['ma5', 'ma10', 'ma20', 'ma30', 'ma60', 'strategy_fast_ma'],
  );
  const custom = getMovingAverageLines({ fast_ma_window: 7, slow_ma_window: 42 });
  assert.deepEqual(
    custom.slice(-2).map((line) => line.label),
    ['MA7（规则短期）', 'MA42（规则中期）'],
  );
  const chart = createPriceChartOptions(bars, mixed, [], false);
  assert.deepEqual(chart.series.find((line) => line.name === 'MA5').data, [null, 2.01]);
  const fast = chart.series.find((line) => line.name === 'MA7（规则短期）');
  assert.deepEqual(fast.data, [null, 2.08]);
  assert.equal(fast.connectNulls, false);
  assert.equal(fast.lineStyle.color, mixed.at(-1).color);
});

test('日线与成交量提示转义文本，涨跌幅按前收，成交量颜色按开收', () => {
  const price = createPriceChartOptions(
    bars,
    [{ key: 'ma5', label: '<i>均线</i>', color: '#123456' }],
    [],
    false,
  );
  const volume = createVolumeChartOptions(bars);
  const candle = price.tooltip.formatter([{ dataIndex: 1 }]);
  const amount = volume.tooltip.formatter({ dataIndex: 1 });
  for (const html of [candle, amount]) {
    assert.ok(html.includes('A &amp; &lt;b&gt;&quot;B&quot;&lt;/b&gt;'));
    assert.ok(html.includes('12,345'));
    assert.doesNotMatch(html, /<b>/);
  }
  assert.match(candle, /&lt;i&gt;均线&lt;\/i&gt;/);
  assert.match(candle, /\+5\.00%/);
  assert.match(candle, /2\.0100/);
  assert.match(amount, /1\.23倍/);
  assert.match(amount, /#0f8a6d/);
  const first = price.tooltip.formatter({ dataIndex: 0 });
  assert.match(first, /涨跌幅.*—/);
  assert.doesNotMatch(first, /均线/);
});

test('附图和独立成交量图共用成交量与此前均量，保留平盘配色、缺口和各自布局', () => {
  const data = [
    { ...bars[0], open: '2', volume_mean20_prior: null },
    bars[1],
    { ...bars[0], open: '2', volume_mean20_prior: 0 },
    { ...bars[0], open: '2.2', close: '2.2', volume_mean20_prior: 800 },
  ];
  const price = createPriceChartOptions(data, [], [], false);
  const volume = createVolumeChartOptions(data);
  const [attached, attachedMean] = price.series.slice(-2);
  const [standalone, standaloneMean] = volume.series;
  assert.deepEqual(attached.data, standalone.data);
  assert.deepEqual(
    attached.data.map((item) => item.value),
    [700, 12345, 700, 700],
  );
  const colors = attached.data.map((item) => item.itemStyle.color);
  assert.notEqual(colors[0], colors[1]);
  assert.equal(colors[2], colors[1]);
  assert.equal(colors[3], colors[0]);
  for (const mean of [attachedMean, standaloneMean]) {
    assert.deepEqual(mean.data, [null, 10000, 0, 800]);
    assert.equal(mean.connectNulls, false);
  }
  assert.equal(attached.xAxisIndex, 1);
  assert.equal(attachedMean.yAxisIndex, 1);
  assert.equal(standalone.xAxisIndex, undefined);
  assert.equal(standaloneMean.yAxisIndex, undefined);
  assert.deepEqual([attached.barMaxWidth, standalone.barMaxWidth], [14, 16]);
  assert.deepEqual([attachedMean.lineStyle.width, standaloneMean.lineStyle.width], [1.25, 1.75]);
  assert.equal(standaloneMean.name, volume.legend.data[1]);
  assert.match(volume.tooltip.formatter([{ dataIndex: 2 }]), /相对均量.*—/);
  for (const option of [price, volume]) {
    assert.equal(option.tooltip.formatter([]), '');
    assert.equal(option.tooltip.formatter({ dataIndex: 4 }), '');
  }
});

test('日线与成交量在超过 200 条时同步收窄初始区间，只有附图联动两条横轴', () => {
  for (const [size, start] of [
    [200, 0],
    [201, 60],
  ]) {
    const data = Array(size).fill(bars[0]);
    const price = createPriceChartOptions(data, [], [], false);
    const volume = createVolumeChartOptions(data);
    for (const option of [price, volume]) {
      assert.deepEqual(
        option.dataZoom.map((zoom) => [zoom.type, zoom.start, zoom.end]),
        [
          ['inside', start, 100],
          ['slider', start, 100],
        ],
      );
      for (const zoom of option.dataZoom)
        assert.deepEqual(zoom.xAxisIndex, option === price ? [0, 1] : undefined);
    }
  }
});
