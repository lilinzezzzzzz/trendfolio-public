import type { TooltipComponentOption } from 'echarts';
import type { ResearchSnapshot } from '@/api/types';
import { escapeHtml } from '@/lib/html';
import { formatDailyPrice, formatDailyQuantity } from '../format';
import { COLOR_UP, COLOR_DOWN, isUpBar } from './chart-series';
import { dailyChangeRatio, type MovingAverageLine } from './indicators';

type Bars = ResearchSnapshot['bars'];

export const COLOR_POINTER = '#94a3b8';

const DAILY_CHANGE_FORMAT = new Intl.NumberFormat('zh-CN', {
  style: 'percent',
  signDisplay: 'exceptZero',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const row = (label: string, value: string, color?: string, dot?: string) =>
  `<div style="display:flex;justify-content:space-between;align-items:center;gap:18px;line-height:1.7">` +
  `<span style="display:inline-flex;align-items:center;gap:6px;color:#64748b">${
    dot
      ? `<span style="display:inline-block;width:7px;height:7px;border-radius:999px;background:${dot}"></span>`
      : ''
  }${escapeHtml(label)}</span>` +
  `<strong style="font-weight:600;color:${color ?? '#0f172a'}">${escapeHtml(value)}</strong>` +
  `</div>`;

function dailyTooltip(
  bars: Bars,
  rows: (bar: Bars[number], index: number) => string,
): TooltipComponentOption {
  return {
    trigger: 'axis',
    axisPointer: {
      type: 'cross',
      crossStyle: { color: COLOR_POINTER, width: 1, type: 'dashed' },
      label: { backgroundColor: '#334155', color: '#ffffff', fontSize: 11 },
    },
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
    formatter: (params) => {
      const first = Array.isArray(params) ? params[0] : params;
      const index = first?.dataIndex;
      if (typeof index !== 'number') return '';
      const bar = bars[index];
      if (!bar) return '';
      return (
        `<div style="min-width:176px">` +
        `<div style="font-weight:700;color:#0f172a;margin-bottom:6px;padding-bottom:5px;border-bottom:1px solid #edf2f7">${escapeHtml(bar.trade_date)}</div>` +
        rows(bar, index) +
        '</div>'
      );
    },
  };
}

export function priceTooltip(bars: Bars, activeMA: MovingAverageLine[]) {
  return dailyTooltip(bars, (bar, index) => {
    const open = Number(bar.open);
    const close = Number(bar.close);
    const low = Number(bar.low);
    const high = Number(bar.high);
    const volume = Number(bar.volume);
    const prevClose = Number(bars[index - 1]?.close);
    const change = dailyChangeRatio(close, prevClose);
    const changeText = change == null ? '—' : DAILY_CHANGE_FORMAT.format(change);
    const changeColor =
      change == null || change === 0 ? '#64748b' : change > 0 ? COLOR_UP : COLOR_DOWN;

    const maRows = activeMA
      .map((line) => {
        const val = bar[line.key];
        if (typeof val !== 'number' || !Number.isFinite(val)) return '';
        return row(line.label, formatDailyPrice(val, '—'), '#0f172a', line.color);
      })
      .filter(Boolean)
      .join('');

    return (
      row('开盘价', formatDailyPrice(open, '—')) +
      row('收盘价', formatDailyPrice(close, '—'), changeColor) +
      row('最高价', formatDailyPrice(high, '—')) +
      row('最低价', formatDailyPrice(low, '—')) +
      row('涨跌幅', changeText, changeColor) +
      row('成交量', formatDailyQuantity(volume, '—')) +
      (maRows
        ? `<div style="margin-top:5px;padding-top:5px;border-top:1px solid #edf2f7">${maRows}</div>`
        : '')
    );
  });
}

export function volumeTooltip(bars: Bars) {
  return dailyTooltip(bars, (bar, index) => {
    const vol = Number(bar.volume);
    const mean = bar.volume_mean20_prior;
    const ratio = typeof mean === 'number' && mean > 0 && Number.isFinite(vol) ? vol / mean : null;
    const up = isUpBar(bars, index);
    return (
      row('日成交量', formatDailyQuantity(vol, '—'), up ? COLOR_UP : COLOR_DOWN) +
      row('此前20日均量', formatDailyQuantity(mean)) +
      row('相对均量', ratio == null ? '—' : `${ratio.toFixed(2)}倍`)
    );
  });
}
