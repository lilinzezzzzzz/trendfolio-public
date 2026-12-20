import {
  type Check,
  type Checked,
  checkValue,
  choice,
  entries,
  fields,
  flag,
  invalid,
  list,
  nullable,
  number,
  optional,
  requiredText,
  text,
} from './checks.ts';

const minute: Check<string> = (value, path) => {
  if (typeof value !== 'string' || !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(value))
    invalid(path, 'HH:MM');
};
const tone = optional(choice('key', 'up', 'down', 'caution'));
const reading = optional(nullable(number));
const note = optional(nullable(text));
const side = fields({ amount_cny: reading, shares: reading });

const windowItem = fields({
  status: optional(text),
  reason: optional(text),
  start_minute: optional(minute),
  end_minute: optional(minute),
  prior_minute: optional(nullable(minute)),
  p0: reading,
  p0_type: note,
  trend: optional(text),
  return_pct: reading,
  range_pct: reading,
  close_position_pct: reading,
  pullback_ratio_pct: reading,
  lower_shadow_ratio_pct: reading,
  low_vs_local_low: reading,
  range_vs_local_ratio: reading,
  vwap: reading,
  volume_shares: reading,
  amount_cny: reading,
  local_window: note,
  local_ratio: reading,
  local_label: note,
  local_reason: note,
  previous_session: note,
  previous_session_ratio: reading,
  previous_session_label: note,
  previous_session_reason: note,
  order_flow_main_cny: reading,
  order_flow_super_cny: reading,
  order_flow_small_cny: reading,
  tdx_net_amount_cny: reading,
  order_flow: optional(
    nullable(
      fields({
        status: optional(text),
        main_cny: reading,
        super_cny: reading,
        large_cny: reading,
        mid_cny: reading,
        small_cny: reading,
      }),
    ),
  ),
  tdx_ticks: optional(
    nullable(
      fields({
        buy: optional(side),
        sell: optional(side),
        net_amount_cny: reading,
        buy_ratio_pct: reading,
        sell_ratio_pct: reading,
        price_distribution: optional(
          nullable(
            fields({
              poc_price: reading,
              poc_shares: reading,
              poc_ratio_pct: reading,
              value_area_low: reading,
              value_area_high: reading,
              value_area_coverage_pct: reading,
              price_levels: reading,
            }),
          ),
        ),
      }),
    ),
  ),
});

const thresholds = optional(
  fields({
    heavy_shrink_max: optional(number),
    shrink_max: optional(number),
    expand_min: optional(number),
    heavy_expand_min: optional(number),
  }),
);

const point = fields({
  // 历史手填图表可以只提供时间，缺价和断线点允许 null。
  minute: optional(number),
  time: minute,
  prices: optional(list(nullable(number))),
  returns: optional(list(nullable(number))),
});

export const source = fields({
  label: requiredText,
  url: (value, path): asserts value is string => {
    if (typeof value !== 'string' || !value.startsWith('https://') || !URL.canParse(value)) {
      invalid(path, '有效的 https:// 链接');
    }
  },
});

const highlight = fields({ label: optional(text), text: requiredText, tone });
const checkHighlight: Check<string | Checked<typeof highlight>> = (value, path) => {
  if (typeof value === 'string') requiredText(value, path);
  else checkValue(value, path, highlight);
};

const report = fields({
  session: choice('intraday', 'midday', 'close'),
  symbol: requiredText,
  name: requiredText,
  tradeDate: (value, path): asserts value is string => {
    if (
      typeof value !== 'string' ||
      !/^\d{4}-\d\d-\d\d$/.test(value) ||
      !Number.isFinite(Date.parse(value)) ||
      new Date(value).toISOString().slice(0, 10) !== value
    ) {
      invalid(path, '有效日期 YYYY-MM-DD');
    }
  },
  cutoff: minute,
  window: optional(text),
  generatedAt: optional(text),
  strategy: optional(text),
  contextVersion: optional(text),
  evidenceRequestId: optional(requiredText),
  evidenceMatched: optional(flag),
  evidenceSnapshot: optional(text),
  hasSupplementalSnapshot: optional(flag),
  evidenceMode: optional(text),
  status: optional(text),
  summary: optional(text),
  summaryTone: tone,
  highlights: optional(list(checkHighlight)),
  metrics: optional(
    list(
      fields({
        label: requiredText,
        value: requiredText,
        detail: optional(text),
        tone,
      }),
    ),
  ),
  recentWindows: optional(
    fields({
      definition: optional(text),
      thresholds,
      half_session: optional(nullable(choice('morning', 'afternoon'))),
      available_half_minutes: optional(number),
      windows: optional(entries(windowItem)),
    }),
  ),
  sessionBreakdown: optional(
    fields({
      definition: optional(text),
      thresholds,
      segments: optional(entries(windowItem)),
      daily_close: optional(
        nullable(
          fields({
            close: reading,
            close_minute: optional(nullable(minute)),
            previous_close: reading,
            previous_close_source: note,
            return_pct: reading,
          }),
        ),
      ),
    }),
  ),
  chart: optional(
    fields({
      series: optional(list(requiredText)),
      priceUnits: optional(list(nullable(choice('元', '点')))),
      caption: optional(text),
      description: optional(text),
      points: optional(list(point)),
    }),
  ),
  leverage: optional(entries(fields({ judgment: optional(text), evidence: optional(text), tone }))),
  gaps: optional(list(text)),
  sources: optional(list(source)),
});

export type VolumePriceReportData = Checked<typeof report>;
export type ReportTone = NonNullable<Checked<typeof tone>>;
export type WindowMetricItem = Checked<typeof windowItem>;
export type VolumeRatioThresholds = NonNullable<Checked<typeof thresholds>>;
export type RecentWindowsPayload = NonNullable<VolumePriceReportData['recentWindows']>;
export type SessionBreakdownPayload = NonNullable<VolumePriceReportData['sessionBreakdown']>;
export type DailyCloseData = NonNullable<SessionBreakdownPayload['daily_close']>;
export type ReportChartData = NonNullable<VolumePriceReportData['chart']>;
export type LeverageItem = NonNullable<VolumePriceReportData['leverage']>[string];

export function validateShape(value: unknown): asserts value is VolumePriceReportData {
  checkValue(value, 'report', report);
}
