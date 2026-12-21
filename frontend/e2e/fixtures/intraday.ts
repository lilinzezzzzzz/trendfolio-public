import type { components } from '@/types/api.generated';

type Report = components['schemas']['IntradayReport'];
type Quote = components['schemas']['QuotePoint'];

export function quotePoint(symbol: string, stamp: string, source: string): Quote {
  return {
    symbol,
    source,
    quote_time: stamp,
    fetched_at: stamp,
    price: 1.234,
    bids: [],
    asks: [],
    iopv: null,
    premium_pct: null,
    order_book_imbalance_pct: null,
    bid_total_lots: null,
    ask_total_lots: null,
  };
}

export function archivedReport(symbol: string, day: string, stamp: string, cutoff: string): Report {
  return {
    symbol,
    trade_date: day,
    source: '模拟分钟',
    status: 'ready',
    gaps: [],
    evidence_mode: '事后重建',
    context_version: 'old',
    request_id: 'old-id',
    generated_at: stamp,
    cutoff,
    windows: {},
    motion: [],
    flows: [],
    phases: [],
    profiles: [],
  };
}

export function trendReport(prior: Report, cutoff: string): Report {
  const sample: components['schemas']['TrendPeriod'] = {
    start: '13:03',
    end: '14:02',
    prior_minute: '13:02',
    p0: 1.1,
    close: 1.08,
    high: 1.11,
    high_at: '13:05',
    low: 1.02,
    low_at: '13:50',
    change_bp: -181.82,
    buy_cny: 2e8,
    sell_cny: 4e8,
    bp_per_100m_cny: -30.3,
    buy_bp_per_100m_cny: -90.91,
    sell_bp_per_100m_cny: 45.45,
  };
  return {
    ...prior,
    request_id: 'new-id',
    motion: [
      { minutes: 5, start: '13:58', end: '14:02', speed: -1.235, acceleration_gap: '无前窗' },
    ],
    phases: [
      {
        start: '13:56',
        end: '14:00',
        high_pullback: true,
        missing: [],
        baseline_shares: 1e8,
        baseline_ratio: 2.3,
        level: '放量',
      },
    ],
    flows: [
      {
        start: '13:58',
        end: '14:02',
        buy_cny: 1e8,
        sell_cny: 2e8,
        net_amount_cny: -1e8,
        buy_ratio_pct: 33.33,
      },
    ],
    profiles: [
      {
        days: 5,
        sessions: ['2026-08-07'],
        valid_count: 1,
        poc_price: 1.234,
        value_area_low: 1.22,
        value_area_high: 1.24,
        gaps: { '2026-08-06': '缺少分笔' },
      },
    ],
    cutoff,
    windows: {
      '60m': {
        status: 'ready',
        current: { volume_shares: 123e6, missing: [] },
        periods: {},
        samples: { '2026-08-07': { volume_shares: 1234567, missing: [] } },
      },
      '5m': {
        status: 'partial',
        periods: {},
        samples: { '2026-08-07': { volume_shares: 0, missing: ['13:59'] } },
      },
    },
    trend: {
      previous_day: '2026-08-07',
      previous_close: 1,
      previous_gap: null,
      half_minutes: 62,
      expansions: [],
      periods: {
        since_open: {
          ...sample,
          start: '09:31',
          open: 1,
          p0: 1,
          prior_minute: null,
          from_previous_pct: 8,
          change_bp: 800,
          buy_gap: '方向成交额为零',
          buy_bp_per_100m_cny: null,
          buy_cny: 0,
        },
        '60m': sample,
        quarter_1: { ...sample, end: '13:17' },
        quarter_2: { ...sample, start: '13:18', end: '13:32' },
        quarter_3: { ...sample, start: '13:33', end: '13:47' },
        quarter_4: { ...sample, start: '13:48' },
      },
      path: [
        { minute: '09:31', high: 1.02, low: 1, close: 1.01, vwap: 1.002 },
        { minute: '13:01', close: 1.08, vwap: 1.045 },
        { minute: '14:02', close: 1.08, vwap: 1.06 },
      ],
    },
  };
}
