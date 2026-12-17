export type ReportSession = 'intraday' | 'midday' | 'close';

export type ReportTone = 'key' | 'up' | 'down' | 'caution';

export interface ReportHighlight {
  label?: string;
  text: string;
  tone?: ReportTone;
}

export interface ReportMetric {
  label: string;
  value: string;
  detail?: string;
  tone?: ReportTone;
}

export interface OrderFlowWindowData {
  status?: string;
  main_cny?: number | null;
  super_cny?: number | null;
  large_cny?: number | null;
  mid_cny?: number | null;
  small_cny?: number | null;
}

export interface PriceDistributionData {
  poc_price?: number | null;
  poc_shares?: number | null;
  poc_ratio_pct?: number | null;
  value_area_low?: number | null;
  value_area_high?: number | null;
  value_area_coverage_pct?: number | null;
  price_levels?: number | null;
}

export interface TdxWindowData {
  buy?: { amount_cny?: number | null; shares?: number | null };
  sell?: { amount_cny?: number | null; shares?: number | null };
  net_amount_cny?: number | null;
  buy_ratio_pct?: number | null;
  sell_ratio_pct?: number | null;
  price_distribution?: PriceDistributionData | null;
}

export interface WindowMetricItem {
  status?: string;
  reason?: string;
  start_minute?: string;
  end_minute?: string;
  prior_minute?: string | null;
  p0?: number | null;
  p0_type?: string | null;
  trend?: string;
  return_pct?: number | null;
  range_pct?: number | null;
  close_position_pct?: number | null;
  pullback_ratio_pct?: number | null;
  lower_shadow_ratio_pct?: number | null;
  low_vs_local_low?: number | null;
  range_vs_local_ratio?: number | null;
  vwap?: number | null;
  volume_shares?: number | null;
  amount_cny?: number | null;
  local_window?: string | null;
  local_ratio?: number | null;
  local_label?: string | null;
  local_reason?: string | null;
  previous_session?: string | null;
  previous_session_ratio?: number | null;
  previous_session_label?: string | null;
  previous_session_reason?: string | null;
  order_flow?: OrderFlowWindowData | null;
  tdx_ticks?: TdxWindowData | null;
  order_flow_main_cny?: number | null;
  order_flow_super_cny?: number | null;
  order_flow_small_cny?: number | null;
  tdx_net_amount_cny?: number | null;
}

export interface VolumeRatioThresholds {
  heavy_shrink_max?: number;
  shrink_max?: number;
  expand_min?: number;
  heavy_expand_min?: number;
}

export interface RecentWindowsPayload {
  definition?: string;
  half_session?: 'morning' | 'afternoon' | null;
  available_half_minutes?: number;
  thresholds?: VolumeRatioThresholds;
  windows?: Record<string, WindowMetricItem>;
}

export interface DailyCloseData {
  close?: number | null;
  close_minute?: string | null;
  previous_close?: number | null;
  previous_close_source?: string | null;
  return_pct?: number | null;
}

export interface SessionBreakdownPayload {
  definition?: string;
  thresholds?: VolumeRatioThresholds;
  segments?: Record<string, WindowMetricItem>;
  daily_close?: DailyCloseData | null;
}

export interface LeverageItem {
  judgment?: string;
  evidence?: string;
  tone?: ReportTone;
}

export interface ChartPoint {
  minute?: number;
  time: string;
  prices?: Array<number | null>;
  returns?: Array<number | null>;
}

export interface ReportChartData {
  series?: string[];
  priceUnits?: Array<string | null>;
  description?: string;
  caption?: string;
  points?: ChartPoint[];
}

export interface ReportSource {
  label: string;
  url: string;
}

export interface VolumePriceReportData {
  symbol: string;
  name: string;
  session: ReportSession;
  tradeDate: string;
  window?: string;
  cutoff: string;
  generatedAt?: string;
  strategy?: string;
  contextVersion?: string;
  evidenceRequestId?: string;
  evidenceMatched?: boolean;
  evidenceSnapshot?: string;
  hasSupplementalSnapshot?: boolean;
  evidenceMode?: string;
  status?: string;
  summary?: string;
  summaryTone?: ReportTone;
  highlights?: Array<string | ReportHighlight>;
  metrics?: ReportMetric[];
  recentWindows?: RecentWindowsPayload;
  sessionBreakdown?: SessionBreakdownPayload;
  chart?: ReportChartData;
  leverage?: Record<string, LeverageItem>;
  gaps?: string[];
  sources?: ReportSource[];
}
