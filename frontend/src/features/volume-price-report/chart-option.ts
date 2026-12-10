import type { EChartsOption } from 'echarts';

import { formatSignedPercent, isFiniteNumber } from './format';
import type { ReportChartData } from './types';

function escapeHtml(text: string): string {
  return text
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

export function buildReportChartOption(chart: ReportChartData): EChartsOption | null {
  const seriesNames = chart.series ?? [];
  const points = chart.points ?? [];
  if (!seriesNames.length || !points.length) return null;

  const times = points.map((p) => p.time);
  const afternoonIndex = times.findIndex(
    (t, idx) => idx > 0 && t >= '13:01' && times[idx - 1]! <= '11:30',
  );
  const priceUnits = chart.priceUnits ?? [];
  const colors = ['#2554c7', '#d97706'];

  const series: NonNullable<EChartsOption['series']> = seriesNames.slice(0, 2).map((name, idx) => ({
    name,
    type: 'line',
    showSymbol: points.length <= 16,
    symbolSize: 5,
    connectNulls: false,
    lineStyle: {
      width: idx === 0 ? 2.2 : 1.8,
      type: idx === 0 ? 'solid' : 'dashed',
      color: colors[idx],
    },
    itemStyle: { color: colors[idx] },
    areaStyle:
      idx === 0
        ? {
            color: {
              type: 'linear',
              x: 0,
              y: 0,
              x2: 0,
              y2: 1,
              colorStops: [
                { offset: 0, color: 'rgba(37, 84, 199, 0.14)' },
                { offset: 1, color: 'rgba(37, 84, 199, 0.01)' },
              ],
            },
          }
        : undefined,
    data: points.map((p) => {
      const value = p.returns?.[idx];
      return isFiniteNumber(value) ? Number(value.toFixed(4)) : null;
    }),
    markLine:
      idx === 0
        ? {
            silent: true,
            symbol: 'none',
            label: { fontSize: 11, color: '#64748b' },
            lineStyle: { color: '#cbd5e1', type: 'dashed', width: 1 },
            data: [
              { yAxis: 0, label: { formatter: '0.00%', position: 'insideEndTop' } },
              ...(afternoonIndex > 0
                ? [
                    {
                      xAxis: times[afternoonIndex]!,
                      label: { formatter: '午后开盘', position: 'insideEndTop' as const },
                    },
                  ]
                : []),
            ],
          }
        : undefined,
  }));

  return {
    animationDuration: 240,
    color: colors,
    grid: { top: 44, right: 24, bottom: 34, left: 56 },
    legend: {
      top: 6,
      left: 0,
      textStyle: { color: '#1c1f23', fontSize: 12 },
    },
    tooltip: {
      trigger: 'axis',
      backgroundColor: 'rgba(255, 255, 255, 0.96)',
      borderColor: '#e5eaf1',
      borderWidth: 1,
      textStyle: { color: '#1c1f23', fontSize: 12 },
      formatter(params: unknown) {
        const items = Array.isArray(params) ? params : [];
        const first = items[0] as { dataIndex?: number } | undefined;
        const pointIdx = first?.dataIndex;
        if (typeof pointIdx !== 'number' || !points[pointIdx]) return '';
        const point = points[pointIdx]!;
        const lines = [
          `<div style="font-weight:600;margin-bottom:4px">北京时间 ${escapeHtml(point.time)}</div>`,
        ];
        seriesNames.slice(0, 2).forEach((name, idx) => {
          const ret = point.returns?.[idx];
          const price = point.prices?.[idx];
          const unit = priceUnits[idx] ?? '';
          const toneColor =
            isFiniteNumber(ret) && ret !== 0 ? (ret > 0 ? '#d43838' : '#0f8a6d') : '#64748b';
          const priceText = isFiniteNumber(price)
            ? `${price.toFixed(unit === '点' ? 2 : 3)}${unit ? ` ${escapeHtml(unit)}` : ''} · `
            : '';
          lines.push(
            `<div style="display:flex;justify-content:space-between;gap:14px;font-variant-numeric:tabular-nums">` +
              `<span><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${colors[idx]};margin-right:6px"></span>${escapeHtml(name)}</span>` +
              `<strong style="color:${toneColor}">${priceText}${escapeHtml(formatSignedPercent(ret))}</strong>` +
              `</div>`,
          );
        });
        return lines.join('');
      },
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: times,
      axisLine: { lineStyle: { color: '#cfd8e4' } },
      axisLabel: { color: '#64748b', fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: {
        color: '#64748b',
        fontSize: 11,
        formatter: (value: number) => `${value > 0 ? '+' : ''}${value.toFixed(2)}%`,
      },
      splitLine: { lineStyle: { color: '#eef2f6' } },
    },
    dataZoom: [{ type: 'inside', xAxisIndex: 0 }],
    series,
  };
}
