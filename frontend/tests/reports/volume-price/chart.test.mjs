import assert from 'node:assert/strict';
import { test } from 'node:test';

import '../../register-test-typescript.mjs';

const { buildReportChartOption } =
  await import('../../../src/reports/volume-price/chart-option.ts');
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
