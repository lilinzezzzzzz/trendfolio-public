import type { EChartsOption, LineSeriesOption } from 'echarts';

import type { KeyLevel, ResearchSnapshot, StrategyParameters } from '@/api/types';

export type MAName =
  'ma5' | 'ma10' | 'ma20' | 'ma30' | 'ma60' | 'strategy_fast_ma' | 'strategy_slow_ma';
interface MovingAverageLine {
  key: MAName;
  label: string;
  color: string;
}
const MA_LINES: MovingAverageLine[] = [
  { key: 'ma5', label: 'MA5', color: '#9b6bba' },
  { key: 'ma10', label: 'MA10', color: '#bf872c' },
  { key: 'ma20', label: 'MA20', color: '#2878b8' },
  { key: 'ma30', label: 'MA30', color: '#c56b56' },
  { key: 'ma60', label: 'MA60', color: '#286b59' },
];
const DAILY_CHANGE_FORMAT = new Intl.NumberFormat('zh-CN', {
  style: 'percent',
  signDisplay: 'exceptZero',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function getMovingAverageLines(parameters: StrategyParameters): MovingAverageLine[] {
  const extra: MovingAverageLine[] = [];
  if (parameters) {
    if (![5, 10, 20, 30, 60].includes(parameters.fast_ma_window))
      extra.push({
        key: 'strategy_fast_ma',
        label: `MA${parameters.fast_ma_window}（规则短期）`,
        color: '#7b55a5',
      });
    if (![5, 10, 20, 30, 60].includes(parameters.slow_ma_window))
      extra.push({
        key: 'strategy_slow_ma',
        label: `MA${parameters.slow_ma_window}（规则中期）`,
        color: '#246f79',
      });
  }
  return [...MA_LINES, ...extra];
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
  const maSeries: LineSeriesOption[] = activeMA.map((line) => ({
    name: line.label,
    type: 'line',
    showSymbol: false,
    connectNulls: false,
    data: bars.map((bar) => bar[line.key]),
    lineStyle: { width: 1.5, color: line.color },
    itemStyle: { color: line.color },
  }));
  return {
    animation: false,
    tooltip: { trigger: 'axis' },
    legend: {
      show: false,
      data: ['前复权K线', ...activeMA.map((line) => line.label)],
      selectedMode: false,
    },
    grid: { left: 48, right: 16, top: 40, bottom: 60 },
    xAxis: { type: 'category', data: bars.map((bar) => bar.trade_date), boundaryGap: true },
    yAxis: { scale: true },
    dataZoom: [
      { type: 'inside', start: bars.length > 200 ? 60 : 0, end: 100 },
      { type: 'slider', bottom: 4 },
    ],
    series: [
      {
        name: '前复权K线',
        type: 'candlestick',
        // 类目轴自动补入首个索引维度；价格维度保留内部名称，仅翻译显示名。
        dimensions: [
          { name: 'base', displayName: '日期' },
          { name: 'open', displayName: '开盘价' },
          { name: 'close', displayName: '收盘价' },
          { name: 'lowest', displayName: '最低价' },
          { name: 'highest', displayName: '最高价' },
          { name: 'change', displayName: '涨跌幅', type: 'ordinal' },
        ],
        encode: { tooltip: ['open', 'close', 'lowest', 'highest', 'change'] },
        data: bars.map((bar, index) => {
          const close = Number(bar.close);
          const previousClose = Number(bars[index - 1]?.close);
          const change = (close - previousClose) / previousClose;
          const changeText =
            previousClose > 0 && Number.isFinite(change) ? DAILY_CHANGE_FORMAT.format(change) : '—';
          return [Number(bar.open), close, Number(bar.low), Number(bar.high), changeText];
        }),
        itemStyle: {
          color: '#d94949',
          color0: '#168574',
          borderColor: '#d94949',
          borderColor0: '#168574',
        },
        markLine: {
          silent: true,
          symbol: 'none',
          precision: 4,
          lineStyle: { type: 'dashed', color: '#6b7e89', width: 1 },
          label: {
            formatter: (params) => `${params.name} ${Number(params.value).toFixed(4)}`,
            position: 'insideEndTop',
            fontSize: 10,
          },
          data: levels,
        },
      },
      ...maSeries,
    ],
  };
}

export function createVolumeChartOptions(bars: ResearchSnapshot['bars']): EChartsOption {
  return {
    animation: false,
    tooltip: { trigger: 'axis' },
    legend: { top: 0, data: ['日成交量', '此前20日均量（不含当天）'], selectedMode: false },
    grid: { left: 75, right: 28, top: 60, bottom: 65 },
    xAxis: { type: 'category', data: bars.map((bar) => bar.trade_date) },
    yAxis: { type: 'value' },
    dataZoom: [
      { type: 'inside', start: bars.length > 200 ? 60 : 0, end: 100 },
      { type: 'slider', bottom: 4 },
    ],
    series: [
      {
        name: '日成交量',
        type: 'bar',
        data: bars.map((bar) => Number(bar.volume)),
        itemStyle: { color: '#78988f' },
      },
      {
        name: '此前20日均量（不含当天）',
        type: 'line',
        showSymbol: false,
        connectNulls: false,
        data: bars.map((bar) => bar.volume_mean20_prior),
        lineStyle: { color: '#bf872c', width: 1.5 },
        itemStyle: { color: '#bf872c' },
      },
    ],
  };
}
