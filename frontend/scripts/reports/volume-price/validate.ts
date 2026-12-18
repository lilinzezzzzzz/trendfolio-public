import type {
  VolumePriceReportData,
  WindowMetricItem,
} from '../../../src/reports/volume-price/types';

// Node 发布前和离线浏览器使用同一份校验。保留证据里的扩展字段，不重排或改写原数据。
type Check = (value: unknown, path: string) => void;

class ReportValidationError extends Error {}

function invalid(path: string, expected: string): never {
  throw new ReportValidationError(`${path} 须为${expected}。`);
}

function record(value: unknown, path: string): asserts value is Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) invalid(path, '对象');
}

function fields(checks: Record<string, Check>): Check {
  return (value, path) => {
    record(value, path);
    for (const [key, check] of Object.entries(checks)) {
      check(value[key], `${path}.${key}`);
    }
  };
}

function entries(check: Check): Check {
  return (value, path) => {
    record(value, path);
    for (const [key, item] of Object.entries(value)) check(item, `${path}.${key}`);
  };
}

function list(check: Check): Check {
  return (value, path) => {
    if (!Array.isArray(value)) invalid(path, '列表');
    value.forEach((item, index) => check(item, `${path}[${index}]`));
  };
}

function optional(check: Check): Check {
  return (value, path) => {
    if (value !== undefined) check(value, path);
  };
}

function nullable(check: Check): Check {
  return (value, path) => {
    if (value !== null) check(value, path);
  };
}

function choice(...values: string[]): Check {
  return (value, path) => {
    if (typeof value !== 'string' || !values.includes(value)) invalid(path, values.join('、'));
  };
}

const text: Check = (value, path) => {
  if (typeof value !== 'string') invalid(path, '文本');
};
const requiredText: Check = (value, path) => {
  if (typeof value !== 'string' || !value.trim()) invalid(path, '非空文本');
};
const number: Check = (value, path) => {
  if (!Number.isFinite(value)) invalid(path, '有限数值');
};
const flag: Check = (value, path) => {
  if (typeof value !== 'boolean') invalid(path, '布尔值');
};
const minute: Check = (value, path) => {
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
} satisfies Record<keyof WindowMetricItem, Check>);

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

const source = fields({
  label: requiredText,
  url: (value, path) => {
    if (typeof value !== 'string' || !value.startsWith('https://') || !URL.canParse(value)) {
      invalid(path, '有效的 https:// 链接');
    }
  },
});

const report = fields({
  session: choice('intraday', 'midday', 'close'),
  symbol: requiredText,
  name: requiredText,
  tradeDate: (value, path) => {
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
  highlights: optional(
    list((value, path) => {
      if (typeof value === 'string') requiredText(value, path);
      else fields({ label: optional(text), text: requiredText, tone })(value, path);
    }),
  ),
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
} satisfies Record<keyof VolumePriceReportData, Check>);

function validateShape(value: unknown): asserts value is VolumePriceReportData {
  report(value, 'report');
}

export function validateReport(
  value: unknown,
  stage: 'input' | 'final' = 'final',
): asserts value is VolumePriceReportData {
  checkReport(value, stage);
}

function checkReport(
  value: unknown,
  stage: 'input' | 'final' | 'archive',
): asserts value is VolumePriceReportData {
  validateShape(value);
  if (value.session === 'midday' && value.cutoff !== '11:30')
    invalid('report.cutoff', '午间截止时间 11:30');
  if (value.session === 'close' && value.cutoff !== '15:00')
    invalid('report.cutoff', '日终截止时间 15:00');
  if (stage !== 'archive' && (value.metrics?.length ?? 0) > 3)
    invalid('report.metrics', '至多 3 张指标卡');

  const chart = value.chart;
  if (!chart) return;
  // 指数对照策略可能从证据重建整张图。交付时必须已有序列，缺失的读数可用 null 占位。
  if (stage === 'input' && chart.series === undefined && chart.priceUnits === undefined) return;
  const count = chart.series?.length;
  if (count !== 1 && count !== 2) invalid('report.chart.series', '1 至 2 条序列');
  function checkWidth(items: unknown[] | undefined, path: string) {
    if (items && items.length !== count) invalid(path, `与图表序列一一对应的 ${count} 项`);
  }
  // 输入可暂缺单位。只有匹配证据才能补齐，发布前再校验每个位置。
  if (stage !== 'input' || (chart.priceUnits?.length ?? 0) > count)
    checkWidth(chart.priceUnits, 'report.chart.priceUnits');
  if (
    stage === 'final' &&
    (chart.priceUnits?.includes(null) ||
      (!chart.priceUnits &&
        chart.points?.some((point) => point.prices?.some((price) => price !== null))))
  ) {
    invalid('report.chart.priceUnits', '与价格对应的明确单位');
  }
  chart.points?.forEach((point, index) => {
    checkWidth(point.prices, `report.chart.points[${index}].prices`);
    checkWidth(point.returns, `report.chart.points[${index}].returns`);
  });
}

// 历史报告的个别来源可独立剔除。缺失或错误的核心数据仍须阻止展示。
export function readArchivedReport(value: unknown) {
  record(value, 'report');
  const warnings: string[] = [];
  const data = { ...value };
  // 旧生成器允许用 null 表示未填的可选区块。仅清理读取副本，不补写归档。
  const emptySections = [
    'recentWindows',
    'sessionBreakdown',
    'chart',
    'leverage',
    'metrics',
    'highlights',
    'gaps',
    'sources',
  ].filter((key) => data[key] === null);
  for (const key of emptySections) delete data[key];
  if (emptySections.length) warnings.push(`旧报告的空区块已省略（${emptySections.join('、')}）。`);
  if (Array.isArray(value.sources)) {
    const sources = value.sources.filter((item, index) => {
      try {
        source(item, `report.sources[${index}]`);
        return true;
      } catch (error) {
        if (!(error instanceof ReportValidationError)) throw error;
        return false;
      }
    });
    const ignoredSources = value.sources.length - sources.length;
    if (ignoredSources) warnings.push(`已隐藏 ${ignoredSources} 条格式无效或非 HTTPS 的来源。`);
    data.sources = sources;
  }
  checkReport(data, 'archive');
  if ((data.metrics?.length ?? 0) > 3)
    warnings.push('旧报告的核心指标超过当前 3 张上限，已全部显示。');
  return { data, warnings };
}
