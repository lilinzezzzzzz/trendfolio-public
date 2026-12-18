const hasPrice = (price) => Number.isFinite(price) && price > 0;

function seriesCode(label) {
  const codes = label.match(/\b\d{6}\b/g);
  return codes?.length === 1 ? codes[0] : undefined;
}

function comparisonUnit(comparison) {
  if (comparison?.kind === 'index') return '点';
  if (comparison?.kind === 'peer_etf') return '元';
}

function chartSources(data, evidence) {
  const comparison = evidence.comparison;
  const quotes = [
    { code: data.symbol, unit: '元', bars: evidence.target?.sessions?.[data.tradeDate] },
    {
      code: comparison?.secid?.split('.').pop(),
      unit: comparisonUnit(comparison),
      bars: comparison?.prices,
    },
  ];
  const codes = data.chart.series.map(seriesCode);
  return codes.map((code) => {
    if (!code || codes.filter((c) => c === code).length !== 1) return undefined;
    const matches = quotes.filter((quote) => quote.code === code);
    return matches.length === 1 && matches[0].unit ? matches[0] : undefined;
  });
}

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

  const unit = comparisonUnit(comparison);
  if (!unit) throw new Error('report.chart.priceUnits 无法确认对照类型。');
  const isIndex = comparison.kind === 'index';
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
    codes.every((code, index) => code && seriesCode(chart.series[index]) === code) &&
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
  const sources = chart?.series ? chartSources(data, evidence) : [];
  if (chart?.series) {
    const units = chart.series.map((_, index) => {
      const supplied = chart.priceUnits?.[index];
      const resolved = sources[index]?.unit;
      if (supplied && resolved && supplied !== resolved)
        throw new Error('report.chart.priceUnits 与主证据冲突。');
      return supplied ?? resolved;
    });
    if (units.every(Boolean)) chart.priceUnits = units;
    else if (chart.priceUnits) throw new Error('report.chart.priceUnits 缺少可唯一匹配的主证据。');
  }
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

  const minutes = new Set(evidence.expected_minutes);
  for (const point of chart.points) {
    if (!minutes.has(point.time)) continue;
    point.prices ??= sources.map((source) => source?.bars?.[point.time]?.close ?? null);
  }
}
