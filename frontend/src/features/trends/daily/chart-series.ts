import type { BarSeriesOption, LineSeriesOption } from 'echarts';
import type { ResearchSnapshot } from '@/api/types';

export const COLOR_UP = '#d43838';
export const COLOR_DOWN = '#0f8a6d';
const COLOR_UP_VOLUME = 'rgba(212, 56, 56, 0.52)';
const COLOR_DOWN_VOLUME = 'rgba(15, 138, 109, 0.52)';

export function isUpBar(bars: ResearchSnapshot['bars'], index: number): boolean {
  const bar = bars[index];
  if (!bar) return true;
  const open = Number(bar.open);
  const close = Number(bar.close);
  if (close !== open) return close > open;
  const prevClose = Number(bars[index - 1]?.close);
  return Number.isFinite(prevClose) ? close >= prevClose : true;
}

export function createVolumeSeries(
  bars: ResearchSnapshot['bars'],
  layout: 'attached' | 'standalone',
) {
  const attached = layout === 'attached';
  const axes = attached ? { xAxisIndex: 1, yAxisIndex: 1 } : {};
  return [
    {
      name: '日成交量',
      type: 'bar',
      ...axes,
      barMaxWidth: attached ? 14 : 16,
      data: bars.map((bar, index) => ({
        value: Number(bar.volume),
        itemStyle: {
          color: isUpBar(bars, index) ? COLOR_UP_VOLUME : COLOR_DOWN_VOLUME,
          borderRadius: [2, 2, 0, 0],
        },
      })),
    },
    {
      name: attached ? '20日均量' : '此前20日均量（不含当天）',
      type: 'line',
      ...axes,
      showSymbol: false,
      connectNulls: false,
      data: bars.map((bar) => bar.volume_mean20_prior),
      lineStyle: { color: '#d97706', width: attached ? 1.25 : 1.75 },
      itemStyle: { color: '#d97706' },
    },
  ] satisfies [BarSeriesOption, LineSeriesOption];
}
