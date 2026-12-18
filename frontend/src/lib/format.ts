const DIRECTIONS: Record<string, string> = {
  up: '向上',
  down: '向下',
  mixed: '方向不明',
  unknown: '数据不足',
};
export const direction = (key: string) => DIRECTIONS[key] ?? key;
export const marketTimestamp = (value: string | null | undefined) =>
  value
    ? new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })
    : '无记录';

/** 入参已是百分数，例如 1.5 显示为 +1.50%。 */
export function formatSignedPercent(value: number | null | undefined, missing = '—'): string {
  if (value == null || !Number.isFinite(value)) return missing;
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`;
}

export function numberToneClass(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value) || value === 0) return 'tone-flat';
  return value > 0 ? 'tone-up' : 'tone-down';
}
