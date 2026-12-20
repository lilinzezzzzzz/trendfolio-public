import { invalid } from './checks.ts';
import { validateShape, type VolumePriceReportData } from './schema.ts';

export const MAX_METRICS = 3;

// 两端都检查完整结构。只有发布入口才限制指标数量和价格单位的补齐阶段。
export function validateStructure(value: unknown): asserts value is VolumePriceReportData {
  checkReport(value, 'structure');
}

export function validateReport(
  value: unknown,
  stage: 'input' | 'final' = 'final',
): asserts value is VolumePriceReportData {
  checkReport(value, stage === 'input' ? 'input' : 'final');
}

function checkReport(
  value: unknown,
  stage: 'input' | 'final' | 'structure',
): asserts value is VolumePriceReportData {
  validateShape(value);
  if (value.session === 'midday' && value.cutoff !== '11:30')
    invalid('report.cutoff', '午间截止时间 11:30');
  if (value.session === 'close' && value.cutoff !== '15:00')
    invalid('report.cutoff', '日终截止时间 15:00');
  if (stage !== 'structure' && (value.metrics?.length ?? 0) > MAX_METRICS)
    invalid('report.metrics', `至多 ${MAX_METRICS} 张指标卡`);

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
