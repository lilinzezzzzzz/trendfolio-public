import assert from 'node:assert/strict';
import { test } from 'node:test';

import '../register-test-typescript.mjs';

const { createPriceChartOptions, createVolumeChartOptions } =
  await import('../../src/features/trends/daily/chart-options.ts');
const { getMovingAverageLines, dailyChangeRatio } =
  await import('../../src/features/trends/daily/indicators.ts');
const { buildReportChartOption } = await import('../../src/reports/volume-price/chart-option.ts');
const { formatCnySigned, formatCnyUnsigned, formatShares, formatPrice, formatSignedPercent } =
  await import('../../src/reports/volume-price/format.ts');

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

test('离线图表提示转义名称、时间和单位，区分元和点的精度与百分数', () => {
  const option = buildReportChartOption({
    series: ['A & <i>"ETF"</i>', '对照'],
    priceUnits: ['元', '点'],
    points: [{ time: '09:31', prices: [1.2367, 1234.567], returns: [2.5, -0.25] }],
  });
  const html = option.tooltip.formatter([{ dataIndex: 0 }]);
  assert.ok(html.includes('A &amp; &lt;i&gt;&quot;ETF&quot;&lt;/i&gt;'));
  assert.match(html, /1\.237 元.*\+2\.50%/);
  assert.match(html, /1234\.57 点.*-0\.25%/);
  assert.equal(option.yAxis.axisLabel.formatter(0), '0.00%');
  const unsafe = buildReportChartOption({
    series: ['<h1>'],
    priceUnits: ['<em>'],
    points: [{ time: '<u>', prices: [1], returns: [null] }],
  });
  const escaped = unsafe.tooltip.formatter([{ dataIndex: 0 }]);
  assert.doesNotMatch(escaped, /<h1>|<em>|<u>/);
  assert.match(escaped, /&lt;u&gt;.*&lt;h1&gt;.*&lt;em&gt;.*待核实/);
});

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

const { formatDailyQuantity, formatDailyPrice, forecastDirectionLabels, directionToneClass } =
  await import('../../src/features/trends/format.ts');
const { formatSignedPercent: signedPercent, numberToneClass } =
  await import('../../src/lib/format.ts');
const { pct, price, ratio } = await import('../../src/features/trends/intraday/intraday-format.ts');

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

const { buildRecentRows, buildSessionRows } =
  await import('../../src/reports/volume-price/indicator-rows.ts');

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
