const hasPrice = (price) => Number.isFinite(price) && price > 0;
const hasCode = (label, code) =>
  code && typeof label === 'string' && label.match(/\b\d{6}\b/g)?.includes(code);

function alignedChart(data, evidence) {
  const times = evidence.expected_minutes;
  const aligned = evidence.aligned;
  const comparison = evidence.comparison;
  const opening = evidence.target?.sessions?.[data.tradeDate]?.[times?.[0]]?.open;
  const comparisonOpening = comparison?.prices?.[times?.[0]]?.open;
  if (
    times?.[0] !== '09:31' ||
    times.at(-1) !== data.cutoff ||
    times.length !== aligned?.length ||
    !aligned.every(
      (row, i) =>
        row.minute_end === times[i] &&
        [row.etf, row.comparison, row.etf_return_pct, row.comparison_return_pct].every(
          Number.isFinite,
        ),
    ) ||
    !comparison?.secid ||
    ![opening, comparisonOpening].every(hasPrice)
  )
    return;

  const isIndex = comparison.kind === 'index';
  const unit = isIndex ? '点' : '元';
  return {
    series: [
      data.symbol + ' ' + data.name,
      (isIndex ? '跟踪指数 ' : '同指数 ETF ') + comparison.secid.split('.').pop(),
    ],
    priceUnits: ['元', unit],
    description: `涨跌幅按各自首个完整分钟的开盘价计算，标的为 ${opening} 元，对照为 ${comparisonOpening} ${unit}。`,
    caption: `北京时间 09:31–${data.cutoff}，各点为完整分钟收价。`,
    points: aligned.map((row, index) => ({
      minute: index + 1,
      time: row.minute_end,
      prices: [row.etf, row.comparison],
      returns: [row.etf_return_pct, row.comparison_return_pct],
    })),
  };
}

function hasQuotedChart(chart, times, codes, units) {
  return (
    times.length >= 2 &&
    chart?.series?.length === codes.length &&
    codes.every((code, index) => hasCode(chart.series[index], code)) &&
    units.every((unit, index) => chart.priceUnits?.[index] === unit) &&
    chart.points?.length === times.length &&
    chart.points.every(
      (point, index) =>
        point.time === times[index] &&
        Number.isFinite(point.minute) &&
        (index === 0 || point.minute > chart.points[index - 1].minute) &&
        point.prices?.length === codes.length &&
        point.prices.every(hasPrice) &&
        point.returns?.length === codes.length &&
        point.returns.every(Number.isFinite),
    )
  );
}

function useTargetOnly(data, evidence, indexCode) {
  const times = evidence.expected_minutes;
  const indexLabel = indexCode ? `跟踪指数 ${indexCode}` : '跟踪指数';
  const gap = [
    `${indexLabel} 缺少完整同窗分钟行情。`,
    ...(evidence.data_gate?.comparison_gaps ?? []),
  ].join(' ');
  data.gaps = [...(data.gaps ?? []), gap];
  if (hasQuotedChart(data.chart, times, [data.symbol], ['元'])) {
    data.chart.description = [gap, data.chart.description].filter(Boolean).join(' ');
    return;
  }

  const bars = evidence.target?.sessions?.[data.tradeDate] ?? {};
  const first = times.find(
    (minute) => hasPrice(bars[minute]?.open) && hasPrice(bars[minute]?.close),
  );
  const opening = bars[first]?.open;
  data.chart = {
    series: [data.symbol + ' ' + data.name],
    priceUnits: ['元'],
    description: first
      ? `${gap} 图中涨跌幅按 ${first} 分钟开盘价 ${opening} 元计算。`
      : `${gap} 标的分钟行情不足，走势待核实。`,
    caption: `北京时间 ${times[0]}–${data.cutoff}，各点为完整分钟收价，缺口断线显示。`,
    points: first
      ? times.map((time, index) => {
          const close = bars[time]?.close;
          return {
            minute: index + 1,
            time,
            prices: [hasPrice(close) ? close : null],
            returns: [hasPrice(close) ? (close / opening - 1) * 100 : null],
          };
        })
      : [],
  };
}

export function prepareChart(data, evidence) {
  const chart = data.chart;
  const policy = evidence.comparison_policy;
  if (policy?.allow_peer_fallback === false) {
    const times = evidence.expected_minutes;
    const indexCode = policy.index_secid?.split('.').pop();
    const comparison = evidence.comparison;
    const fromEvidence =
      comparison?.kind === 'index' && comparison.secid === policy.index_secid
        ? alignedChart(data, evidence)
        : undefined;
    if (!fromEvidence) {
      useTargetOnly(data, evidence, indexCode);
      return;
    }
    const chartTimes = new Set(
      Array.isArray(chart?.points) ? chart.points.map((point) => point.time) : [],
    );
    const expectedChartTimes = times.filter((time) => chartTimes.has(time));
    if (hasQuotedChart(chart, expectedChartTimes, [data.symbol, indexCode], ['元', '点'])) return;
    data.chart = fromEvidence;
    return;
  }

  if (chart === undefined) {
    data.chart = alignedChart(data, evidence);
    return;
  }

  if (!chart?.points?.length || !chart.series?.length) return;
  if (chart.priceUnits?.length && chart.points.every((point) => Array.isArray(point.prices)))
    return;

  const quotes = [
    { code: data.symbol, unit: '元', bars: evidence.target?.sessions?.[data.tradeDate] },
    {
      code: evidence.comparison?.secid?.split('.').pop(),
      unit: evidence.comparison?.kind === 'index' ? '点' : '元',
      bars: evidence.comparison?.prices,
    },
  ];
  const sources = chart.series.map((label) => quotes.find((quote) => hasCode(label, quote.code)));
  chart.priceUnits = sources.map(
    (source, index) => chart.priceUnits?.[index] ?? source?.unit ?? null,
  );
  const minutes = new Set(evidence.expected_minutes);
  for (const point of chart.points) {
    if (!minutes.has(point.time)) continue;
    point.prices ??= sources.map((source) => source?.bars?.[point.time]?.close ?? null);
  }
}
