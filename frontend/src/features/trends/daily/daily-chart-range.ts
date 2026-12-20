export const RANGE_PRESETS = [
  { key: '1m', label: '近1月', bars: 22 },
  { key: '3m', label: '近3月', bars: 66 },
  { key: '6m', label: '近6月', bars: 132 },
  { key: '1y', label: '近1年', bars: 250 },
  { key: 'all', label: '全部', bars: null },
] as const;

export type RangePreset = (typeof RANGE_PRESETS)[number];

export function dailyRange(count: number, preset: RangePreset) {
  if (!count) return null;
  return {
    startValue: preset.bars === null ? 0 : Math.max(0, count - preset.bars),
    endValue: count - 1,
  };
}
