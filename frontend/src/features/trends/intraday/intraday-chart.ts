import type { EChartsOption } from 'echarts';
import type { IntradayTrend } from '@/api/intraday';

export function priceChart(path: IntradayTrend['path']): EChartsOption {
  const points = path.flatMap((p) => (p.minute === '13:01' ? [null, p] : [p]));
  const labels = points.map((p) => p?.minute ?? '午休');
  return {
    animation: false,
    legend: {
      top: 0,
      data: ['收价', '累计 VWAP', '成交量（万份）'],
      textStyle: { fontSize: 11, color: '#64748b' },
    },
    grid: [
      { left: 52, right: 16, top: 52, height: 150 },
      { left: 52, right: 16, top: 222, height: 52 },
    ],
    tooltip: { trigger: 'axis', confine: true },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    xAxis: [0, 1].map((gridIndex) => ({
      type: 'category',
      gridIndex,
      data: labels,
      axisLabel: { show: gridIndex === 1, hideOverlap: true },
      axisTick: { show: false },
    })),
    yAxis: [0, 1].map((gridIndex) => ({
      type: 'value',
      gridIndex,
      scale: gridIndex === 0,
      splitNumber: gridIndex === 0 ? 4 : 2,
      axisLabel: { fontSize: 10 },
      splitLine: { lineStyle: { color: '#94a3b82b' } },
    })),
    series: [
      {
        type: 'line',
        name: '收价',
        showSymbol: false,
        itemStyle: { color: '#3566e6' },
        lineStyle: { width: 2 },
        data: points.map((p) => p?.close ?? null),
      },
      {
        type: 'line',
        name: '累计 VWAP',
        showSymbol: false,
        itemStyle: { color: '#d97706' },
        lineStyle: { width: 1.6 },
        data: points.map((p) => (p?.vwap == null ? null : Number(p.vwap.toFixed(5)))),
      },
      {
        type: 'bar',
        name: '成交量（万份）',
        xAxisIndex: 1,
        yAxisIndex: 1,
        itemStyle: { color: '#6999cd' },
        data: points.map((p) => (p?.volume_shares == null ? null : p.volume_shares / 1e4)),
      },
    ],
  };
}
