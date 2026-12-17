import type { ResearchSnapshot, StrategyParameters } from '@/api/types';

type Bar = ResearchSnapshot['bars'][number];
type MAKey = Extract<keyof Bar, `ma${number}` | 'strategy_fast_ma' | 'strategy_slow_ma'>;

export interface MovingAverageLine {
  key: MAKey;
  label: string;
  color: string;
  defaultVisible: boolean;
}

const standard = [
  { window: 5, color: '#8b5cf6', defaultVisible: true },
  { window: 10, color: '#d97706', defaultVisible: true },
  { window: 20, color: '#2563eb', defaultVisible: true },
  { window: 30, color: '#db2777', defaultVisible: false },
  { window: 60, color: '#0d9488', defaultVisible: false },
] as const;

export const standardMovingAverages = standard.map(({ window, color, defaultVisible }) => ({
  key: `ma${window}` as const,
  label: `MA${window}`,
  color,
  defaultVisible,
}));

export function getMovingAverageLines(parameters: StrategyParameters): MovingAverageLine[] {
  const lines: MovingAverageLine[] = [...standardMovingAverages];
  if (!parameters) return lines;
  if (!standard.some((line) => line.window === parameters.fast_ma_window)) {
    lines.push({
      key: 'strategy_fast_ma',
      label: `MA${parameters.fast_ma_window}（规则短期）`,
      color: '#7c3aed',
      defaultVisible: true,
    });
  }
  if (!standard.some((line) => line.window === parameters.slow_ma_window)) {
    lines.push({
      key: 'strategy_slow_ma',
      label: `MA${parameters.slow_ma_window}（规则中期）`,
      color: '#0891b2',
      defaultVisible: true,
    });
  }
  return lines;
}

/** 相邻前复权收盘价的变化比率。0.01 表示上涨 1%，与 K 线开收方向无关。 */
export function dailyChangeRatio(close: number | null, previousClose: number | null) {
  if (
    close == null ||
    previousClose == null ||
    previousClose <= 0 ||
    !Number.isFinite(close) ||
    !Number.isFinite(previousClose)
  )
    return null;
  const change = (close - previousClose) / previousClose;
  return Number.isFinite(change) ? change : null;
}
