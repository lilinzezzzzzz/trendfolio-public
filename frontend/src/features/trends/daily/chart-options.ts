import type { EChartsOption, LineSeriesOption } from 'echarts';

import type { KeyLevel, ResearchSnapshot } from '@/api/types';
import { escapeHtml } from '@/lib/html';
import { dailyChangeRatio, type MovingAverageLine } from './indicators';
import { formatDailyPrice, formatDailyQuantity } from '../format';

const COLOR_UP = '#d43838';
const COLOR_DOWN = '#0f8a6d';
const COLOR_UP_VOLUME = 'rgba(212, 56, 56, 0.52)';
const COLOR_DOWN_VOLUME = 'rgba(15, 138, 109, 0.52)';
const COLOR_AXIS = '#cbd5e1';
const COLOR_SPLIT = '#edf2f7';
const COLOR_LABEL = '#64748b';
const COLOR_POINTER = '#94a3b8';

const DAILY_CHANGE_FORMAT = new Intl.NumberFormat('zh-CN', {
  style: 'percent',
  signDisplay: 'exceptZero',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function formatCompactVolume(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1e8) return `${(value / 1e8).toFixed(2)}亿`;
  if (abs >= 1e4) return `${(value / 1e4).toFixed(0)}万`;
  return formatDailyQuantity(value, '—');
}

function isUpBar(bars: ResearchSnapshot['bars'], index: number): boolean {
  const bar = bars[index];
  if (!bar) return true;
  const open = Number(bar.open);
  const close = Number(bar.close);
  if (close !== open) return close > open;
  const prevClose = Number(bars[index - 1]?.close);
  return Number.isFinite(prevClose) ? close >= prevClose : true;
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

const TOOLTIP_SURFACE = {
  confine: true,
  backgroundColor: 'rgba(255, 255, 255, 0.96)',
  borderColor: '#dbe2ec',
  borderWidth: 1,
  padding: [10, 12],
  textStyle: {
    color: '#0f172a',
    fontSize: 12,
  },
  extraCssText:
    'border-radius: 10px; box-shadow: 0 8px 24px rgba(15, 23, 42, 0.10); backdrop-filter: blur(6px); font-variant-numeric: tabular-nums;',
};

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
  const initialStart = bars.length > 200 ? 60 : 0;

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
    tooltip: {
      trigger: 'axis',
      axisPointer: {
        type: 'cross',
        crossStyle: { color: COLOR_POINTER, width: 1, type: 'dashed' },
        label: {
          backgroundColor: '#334155',
          color: '#ffffff',
          fontSize: 11,
        },
      },
      ...TOOLTIP_SURFACE,
      formatter: (rawParams) => {
        const list = Array.isArray(rawParams) ? rawParams : [rawParams];
        const first = list[0];
        const index = typeof first?.dataIndex === 'number' ? first.dataIndex : -1;
        const bar = bars[index];
        if (!bar) return '';
        const open = Number(bar.open);
        const close = Number(bar.close);
        const low = Number(bar.low);
        const high = Number(bar.high);
        const volume = Number(bar.volume);
        const prevClose = Number(bars[index - 1]?.close);
        const change = dailyChangeRatio(close, prevClose);
        const changeText = change == null ? '—' : DAILY_CHANGE_FORMAT.format(change);
        const changeColor =
          change == null || change === 0 ? COLOR_LABEL : change > 0 ? COLOR_UP : COLOR_DOWN;

        const row = (label: string, value: string, color?: string, dot?: string) =>
          `<div style="display:flex;justify-content:space-between;align-items:center;gap:18px;line-height:1.7">` +
          `<span style="display:inline-flex;align-items:center;gap:6px;color:#64748b">${
            dot
              ? `<span style="display:inline-block;width:7px;height:7px;border-radius:999px;background:${dot}"></span>`
              : ''
          }${escapeHtml(label)}</span>` +
          `<strong style="font-weight:600;color:${color ?? '#0f172a'}">${escapeHtml(value)}</strong>` +
          `</div>`;

        const maRows = activeMA
          .map((line) => {
            const val = bar[line.key];
            if (typeof val !== 'number' || !Number.isFinite(val)) return '';
            return row(line.label, formatDailyPrice(val, '—'), '#0f172a', line.color);
          })
          .filter(Boolean)
          .join('');

        return (
          `<div style="min-width:176px">` +
          `<div style="font-weight:700;color:#0f172a;margin-bottom:6px;padding-bottom:5px;border-bottom:1px solid #edf2f7">${escapeHtml(bar.trade_date)}</div>` +
          row('开盘价', formatDailyPrice(open, '—')) +
          row('收盘价', formatDailyPrice(close, '—'), changeColor) +
          row('最高价', formatDailyPrice(high, '—')) +
          row('最低价', formatDailyPrice(low, '—')) +
          row('涨跌幅', changeText, changeColor) +
          row('成交量', formatDailyQuantity(volume, '—')) +
          (maRows
            ? `<div style="margin-top:5px;padding-top:5px;border-top:1px solid #edf2f7">${maRows}</div>`
            : '') +
          `</div>`
        );
      },
    },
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
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1], start: initialStart, end: 100 },
      { type: 'slider', xAxisIndex: [0, 1], start: initialStart, end: 100, ...SLIDER_STYLE },
    ],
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
      {
        name: '日成交量',
        type: 'bar',
        xAxisIndex: 1,
        yAxisIndex: 1,
        barMaxWidth: 14,
        data: bars.map((bar, index) => ({
          value: Number(bar.volume),
          itemStyle: {
            color: isUpBar(bars, index) ? COLOR_UP_VOLUME : COLOR_DOWN_VOLUME,
            borderRadius: [2, 2, 0, 0],
          },
        })),
      },
      {
        name: '20日均量',
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 1,
        showSymbol: false,
        connectNulls: false,
        data: bars.map((bar) => bar.volume_mean20_prior),
        lineStyle: { color: '#d97706', width: 1.25 },
        itemStyle: { color: '#d97706' },
      },
    ],
  };
}

export function createVolumeChartOptions(bars: ResearchSnapshot['bars']): EChartsOption {
  const initialStart = bars.length > 200 ? 60 : 0;
  return {
    animation: false,
    tooltip: {
      trigger: 'axis',
      axisPointer: {
        type: 'cross',
        crossStyle: { color: COLOR_POINTER, width: 1, type: 'dashed' },
        label: { backgroundColor: '#334155', color: '#ffffff', fontSize: 11 },
      },
      ...TOOLTIP_SURFACE,
      formatter: (rawParams) => {
        const list = Array.isArray(rawParams) ? rawParams : [rawParams];
        const first = list[0];
        const index = typeof first?.dataIndex === 'number' ? first.dataIndex : -1;
        const bar = bars[index];
        if (!bar) return '';
        const vol = Number(bar.volume);
        const mean = bar.volume_mean20_prior;
        const ratio =
          typeof mean === 'number' && mean > 0 && Number.isFinite(vol) ? vol / mean : null;
        const up = isUpBar(bars, index);
        const row = (label: string, value: string, color?: string) =>
          `<div style="display:flex;justify-content:space-between;gap:18px;line-height:1.7">` +
          `<span style="color:#64748b">${escapeHtml(label)}</span>` +
          `<strong style="font-weight:600;color:${color ?? '#0f172a'}">${escapeHtml(value)}</strong>` +
          `</div>`;
        return (
          `<div style="min-width:176px">` +
          `<div style="font-weight:700;color:#0f172a;margin-bottom:6px;padding-bottom:5px;border-bottom:1px solid #edf2f7">${escapeHtml(bar.trade_date)}</div>` +
          row('日成交量', formatDailyQuantity(vol, '—'), up ? COLOR_UP : COLOR_DOWN) +
          row('此前20日均量', formatDailyQuantity(mean)) +
          row('相对均量', ratio == null ? '—' : `${ratio.toFixed(2)}倍`) +
          `</div>`
        );
      },
    },
    legend: {
      top: 0,
      left: 0,
      itemWidth: 12,
      itemHeight: 8,
      textStyle: { color: COLOR_LABEL, fontSize: 12 },
      data: ['日成交量', '此前20日均量（不含当天）'],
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
    dataZoom: [
      { type: 'inside', start: initialStart, end: 100 },
      { type: 'slider', start: initialStart, end: 100, ...SLIDER_STYLE },
    ],
    series: [
      {
        name: '日成交量',
        type: 'bar',
        barMaxWidth: 16,
        data: bars.map((bar, index) => ({
          value: Number(bar.volume),
          itemStyle: {
            color: isUpBar(bars, index) ? COLOR_UP_VOLUME : COLOR_DOWN_VOLUME,
            borderRadius: [2, 2, 0, 0],
          },
        })),
      },
      {
        name: '此前20日均量（不含当天）',
        type: 'line',
        showSymbol: false,
        connectNulls: false,
        data: bars.map((bar) => bar.volume_mean20_prior),
        lineStyle: { color: '#d97706', width: 1.75 },
        itemStyle: { color: '#d97706' },
      },
    ],
  };
}
