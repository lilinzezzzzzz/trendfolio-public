// 基线和合成行情共用标的及参考价；数量仅用于隔离数据库的初始基线。
export const syntheticTargets = [
  { symbol: '515880', name: '合成通信测试ETF', price: 1, quantity: 1000 },
  { symbol: '588170', name: '合成半导体测试ETF', price: 2, quantity: 500 },
] as const;
