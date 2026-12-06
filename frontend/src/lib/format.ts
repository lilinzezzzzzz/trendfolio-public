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
