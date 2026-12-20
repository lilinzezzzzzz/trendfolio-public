import { formatPrice, isFiniteNumber, minuteStart } from './format';
import type {
  DailyCloseData,
  RecentWindowsPayload,
  SessionBreakdownPayload,
  WindowMetricItem,
} from '../../../contracts/volume-price/schema';

export interface IndicatorRow {
  key: string;
  label: string;
  item: WindowMetricItem;
  /** 实际覆盖时间（分钟起始时刻–结束时刻），缺省时显示分钟线标签。 */
  interval?: string;
  /** 涨跌与振幅的基准说明。 */
  baseline?: string;
  /** 全天行附带的日涨跌（较昨收）。 */
  dailyClose?: DailyCloseData | null;
}

const WINDOW_TITLES: Record<string, string> = {
  '5m': '5 分钟',
  '15m': '15 分钟',
  '30m': '30 分钟',
  '60m': '60 分钟',
};
const SEGMENT_TITLES: Record<string, string> = {
  full_day: '全天',
  morning: '上午',
  afternoon: '午后',
};

function segmentInterval(item: WindowMetricItem): string | undefined {
  if (item.status !== 'ready' || !item.start_minute || !item.end_minute) return undefined;
  const start = minuteStart(item.start_minute);
  return start ? `${start}–${item.end_minute}` : undefined;
}

function segmentBaseline(key: string, item: WindowMetricItem): string | undefined {
  if (item.status !== 'ready' || !isFiniteNumber(item.p0)) return undefined;
  if (item.p0_type === 'window_open' && item.start_minute) {
    return `较 ${item.start_minute} 首分钟开盘 ${formatPrice(item.p0)}`;
  }
  if (item.p0_type === 'prior_close') {
    const prior = item.prior_minute ?? (key === 'afternoon' ? '11:30' : null);
    return prior
      ? `较 ${prior} 收价 ${formatPrice(item.p0)}`
      : `较前一分钟收价 ${formatPrice(item.p0)}`;
  }
  return `基准 ${formatPrice(item.p0)}`;
}

export function buildRecentRows(recent?: RecentWindowsPayload): IndicatorRow[] {
  const windows = recent?.windows;
  if (!windows) return [];
  const ordered = Object.keys(WINDOW_TITLES).filter((key) => Object.hasOwn(windows, key));
  for (const key of Object.keys(windows)) {
    if (!Object.hasOwn(WINDOW_TITLES, key)) ordered.push(key);
  }
  return ordered.map((key) => ({
    key,
    label: typeof WINDOW_TITLES[key] === 'string' ? WINDOW_TITLES[key] : key,
    item: windows[key] ?? {},
  }));
}

export function buildSessionRows(breakdown?: SessionBreakdownPayload): IndicatorRow[] {
  const segments = breakdown?.segments;
  if (!segments) return [];
  return Object.keys(SEGMENT_TITLES)
    .filter((k) => Object.hasOwn(segments, k))
    .map((key) => {
      const item = segments[key] ?? {};
      return {
        key,
        label: SEGMENT_TITLES[key] ?? key,
        item,
        interval: segmentInterval(item),
        baseline: segmentBaseline(key, item),
        dailyClose: key === 'full_day' ? (breakdown.daily_close ?? null) : null,
      };
    });
}
