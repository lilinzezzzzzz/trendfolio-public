import type { TagColor } from '@douyinfe/semi-ui/lib/es/tag';

import type { ReportTone, VolumeRatioThresholds } from './types';

export const SESSION_LABELS = {
  intraday: '盘中纯指标',
  midday: '午间指标',
  close: '盘后纯指标',
} as const;

export function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

export function formatSignedPercent(value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return '待核实';
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toFixed(2)}%`;
}

export function formatPrice(value: number | null | undefined): string {
  return isFiniteNumber(value) ? value.toFixed(3) : '待核实';
}

/** 分钟线以结束时间命名；返回该分钟的起始时刻，例如 09:31 → 09:30。 */
export function minuteStart(minuteEnd: string): string | null {
  const match = /^(\d{2}):(\d{2})$/.exec(minuteEnd);
  if (!match) return null;
  const total = Number(match[1]) * 60 + Number(match[2]) - 1;
  if (total < 0) return null;
  const hours = String(Math.floor(total / 60)).padStart(2, '0');
  const minutes = String(total % 60).padStart(2, '0');
  return `${hours}:${minutes}`;
}

export function formatShares(value: number | null | undefined): string {
  if (!isFiniteNumber(value) || value <= 0) return '待核实';
  if (value >= 1e8) return `${(value / 1e8).toFixed(2)} 亿份`;
  if (value >= 1e4) return `${(value / 1e4).toFixed(1)} 万份`;
  return `${Math.round(value)} 份`;
}

export function formatCnySigned(value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return '待核实';
  const sign = value > 0 ? '+' : value < 0 ? '-' : '';
  const abs = Math.abs(value);
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(2)} 亿`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(0)} 万`;
  return `${sign}${Math.round(abs)} 元`;
}

export function formatCnyUnsigned(value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return '待核实';
  const abs = Math.abs(value);
  if (abs >= 1e8) return `${(abs / 1e8).toFixed(2)} 亿`;
  if (abs >= 1e4) return `${(abs / 1e4).toFixed(0)} 万`;
  return `${Math.round(abs)} 元`;
}

export function toneToTagColor(tone?: ReportTone): TagColor {
  if (tone === 'up') return 'red';
  if (tone === 'down') return 'green';
  if (tone === 'key') return 'blue';
  if (tone === 'caution') return 'amber';
  return 'grey';
}

export function trendToTagColor(trend?: string | null): TagColor {
  if (trend === '上涨') return 'red';
  if (trend === '下跌') return 'green';
  if (trend === '震荡横盘') return 'blue';
  return 'grey';
}

export function ratioLabelToTagColor(label?: string | null): TagColor {
  if (label === '显著放量' || label === '放量') return 'blue';
  if (label === '显著缩量' || label === '缩量' || label === '待核实') return 'amber';
  return 'grey';
}

export function formatThresholdLegend(thresholds?: VolumeRatioThresholds): string {
  const hs = isFiniteNumber(thresholds?.heavy_shrink_max)
    ? thresholds.heavy_shrink_max.toFixed(2)
    : '0.55';
  const s = isFiniteNumber(thresholds?.shrink_max) ? thresholds.shrink_max.toFixed(2) : '0.70';
  const e = isFiniteNumber(thresholds?.expand_min) ? thresholds.expand_min.toFixed(2) : '1.30';
  const he = isFiniteNumber(thresholds?.heavy_expand_min)
    ? thresholds.heavy_expand_min.toFixed(2)
    : '1.80';
  return (
    `量比试行参考：≤${hs}x 显著缩量 · ${hs}–${s}x 缩量 · ${s}–${e}x 平量 · ${e}–${he}x 放量 · ≥${he}x 显著放量` +
    '（价格状态：> +0.15% 上涨 · < -0.15% 下跌 · ±0.15% 内震荡横盘）。'
  );
}
