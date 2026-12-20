import {
  checkValue,
  record,
  ReportValidationError,
} from '../../../contracts/volume-price/checks.ts';
import { source } from '../../../contracts/volume-price/schema.ts';
import { MAX_METRICS, validateStructure } from '../../../contracts/volume-price/validate.ts';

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
        checkValue(item, `report.sources[${index}]`, source);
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
  validateStructure(data);
  if ((data.metrics?.length ?? 0) > MAX_METRICS)
    warnings.push(`旧报告的核心指标超过当前 ${MAX_METRICS} 张上限，已全部显示。`);
  return { data, warnings };
}
