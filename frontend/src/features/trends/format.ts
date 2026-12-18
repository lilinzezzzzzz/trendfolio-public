export const forecastDirectionLabels = { up: '偏上行', down: '偏下行', flat: '偏平稳' } as const;

export function directionToneClass(value: string) {
  if (value === 'up') return 'tone-up';
  if (value === 'down') return 'tone-down';
  return 'tone-flat';
}

export function formatDailyPrice(value: number | null, missing = '样本不足') {
  return value != null && Number.isFinite(value) ? value.toFixed(4) : missing;
}

const quantityFormat = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
export function formatDailyQuantity(value: number | null, missing = '样本不足') {
  return value != null && Number.isFinite(value) ? quantityFormat.format(value) : missing;
}
