import type { EChartsOption, LineSeriesOption } from 'echarts';

import type { KeyLevel, ResearchSnapshot } from '@/api/types';
import type { MovingAverageLine } from './indicators';
import { formatDailyPrice, formatDailyQuantity } from '../format';
import { COLOR_UP, COLOR_DOWN, createVolumeSeries } from './chart-series';
import { COLOR_POINTER, priceTooltip, volumeTooltip } from './chart-tooltip';

const COLOR_AXIS = '#cbd5e1';
const COLOR_SPLIT = '#edf2f7';
const COLOR_LABEL = '#64748b';

function formatCompactVolume(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1e8) return `${(value / 1e8).toFixed(2)}亿`;
  if (abs >= 1e4) return `${(value / 1e4).toFixed(0)}万`;
  return formatDailyQuantity(value, '—');
}

const SLIDER_STYLE = {
  height: 22,
  bottom: 6,
  borderColor: '#e2e8f0',
  backgroundColor: '#f8fafc',
  fillerColor: 'rgba(37, 84, 199, 0.12)',
  handleSize: '90%',
  handleStyle: { color: '#2554c7', borderColor: '#2554c7' },
  moveHandleStyle: { color: '#94a3b8' },
  dataBackground: {
    lineStyle: { color: '#cbd5e1', width: 1 },
    areaStyle: { color: '#e2e8f0', opacity: 0.45 },
  },
  selectedDataBackground: {
    lineStyle: { color: '#2554c7', width: 1 },
    areaStyle: { color: '#2554c7', opacity: 0.14 },
  },
  textStyle: { color: COLOR_LABEL, fontSize: 11 },
};

function dailyZoom(count: number, xAxisIndex?: number[]): EChartsOption['dataZoom'] {
  const range = { start: count > 200 ? 60 : 0, end: 100, ...(xAxisIndex && { xAxisIndex }) };
  return [
    { type: 'inside', ...range },
    { type: 'slider', ...range, ...SLIDER_STYLE },
  ];
}

export function createPriceChartOptions(
  bars: ResearchSnapshot['bars'],
  activeMA: MovingAverageLine[],
  keyLevels: KeyLevel[],
  showLevels: boolean,
): EChartsOption {
  const level20 = keyLevels?.find((level) => level.window === 20);
  const levels =
    showLevels && level20?.high != null && level20.low != null
      ? [
          { name: '20日高', yAxis: level20.high },
          { name: '20日低', yAxis: level20.low },
        ]
      : [];
  const dates = bars.map((bar) => bar.trade_date);

  const maSeries: LineSeriesOption[] = activeMA.map((line) => ({
    name: line.label,
    type: 'line',
    xAxisIndex: 0,
    yAxisIndex: 0,
    showSymbol: false,
    connectNulls: false,
    data: bars.map((bar) => bar[line.key]),
    lineStyle: { width: 1.5, color: line.color },
    itemStyle: { color: line.color },
  }));

  return {
    animation: false,
    axisPointer: {
      link: [{ xAxisIndex: 'all' }],
      lineStyle: { color: COLOR_POINTER, width: 1, type: 'dashed' },
    },
    tooltip: priceTooltip(bars, activeMA),
    legend: {
      show: false,
      data: ['前复权K线', ...activeMA.map((line) => line.label)],
      selectedMode: false,
    },
    grid: [
      { left: 16, right: 64, top: 20, height: 248 },
      { left: 16, right: 64, top: 292, height: 82 },
    ],
    xAxis: [
      {
        type: 'category',
        gridIndex: 0,
        data: dates,
        boundaryGap: true,
        axisLine: { lineStyle: { color: COLOR_AXIS } },
        axisTick: { show: false },
        axisLabel: { show: false },
        axisPointer: { label: { show: false } },
      },
      {
        type: 'category',
        gridIndex: 1,
        data: dates,
        boundaryGap: true,
        axisLine: { lineStyle: { color: COLOR_AXIS } },
        axisTick: { show: false },
        axisLabel: { color: COLOR_LABEL, fontSize: 11, margin: 8 },
      },
    ],
    yAxis: [
      {
        type: 'value',
        gridIndex: 0,
        position: 'right',
        scale: true,
        splitNumber: 4,
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { lineStyle: { color: COLOR_SPLIT, type: 'dashed' } },
        axisLabel: {
          color: COLOR_LABEL,
          fontSize: 11,
          formatter: (value: number) => value.toFixed(3),
        },
      },
      {
        type: 'value',
        gridIndex: 1,
        position: 'right',
        splitNumber: 2,
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { lineStyle: { color: COLOR_SPLIT, type: 'dashed' } },
        axisLabel: {
          color: COLOR_LABEL,
          fontSize: 10,
          formatter: (value: number) => formatCompactVolume(value),
        },
      },
    ],
    dataZoom: dailyZoom(bars.length, [0, 1]),
    series: [
      {
        name: '前复权K线',
        type: 'candlestick',
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: bars.map((bar) => [
          Number(bar.open),
          Number(bar.close),
          Number(bar.low),
          Number(bar.high),
        ]),
        itemStyle: {
          color: COLOR_UP,
          color0: COLOR_DOWN,
          borderColor: COLOR_UP,
          borderColor0: COLOR_DOWN,
        },
        markLine: {
          silent: true,
          symbol: 'none',
          precision: 4,
          lineStyle: { type: 'dashed', color: '#64748b', width: 1 },
          label: {
            formatter: (params) => `${params.name} ${formatDailyPrice(Number(params.value), '—')}`,
            position: 'insideStartTop',
            fontSize: 10,
            color: '#475569',
            backgroundColor: 'rgba(255,255,255,0.85)',
            padding: [1, 4],
            borderRadius: 3,
          },
          data: levels,
        },
      },
      ...maSeries,
      ...createVolumeSeries(bars, 'attached'),
    ],
  };
}

export function createVolumeChartOptions(bars: ResearchSnapshot['bars']): EChartsOption {
  const series = createVolumeSeries(bars, 'standalone');
  return {
    animation: false,
    tooltip: volumeTooltip(bars),
    legend: {
      top: 0,
      left: 0,
      itemWidth: 12,
      itemHeight: 8,
      textStyle: { color: COLOR_LABEL, fontSize: 12 },
      data: series.map((item) => item.name),
      selectedMode: false,
    },
    grid: { left: 16, right: 64, top: 40, bottom: 64 },
    xAxis: {
      type: 'category',
      data: bars.map((bar) => bar.trade_date),
      axisLine: { lineStyle: { color: COLOR_AXIS } },
      axisTick: { show: false },
      axisLabel: { color: COLOR_LABEL, fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      position: 'right',
      splitNumber: 4,
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: COLOR_SPLIT, type: 'dashed' } },
      axisLabel: {
        color: COLOR_LABEL,
        fontSize: 11,
        formatter: (value: number) => formatCompactVolume(value),
      },
    },
    dataZoom: dailyZoom(bars.length),
    series,
  };
}
