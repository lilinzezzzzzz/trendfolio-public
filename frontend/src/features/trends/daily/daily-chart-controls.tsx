import { Checkbox } from '@douyinfe/semi-ui';
import type { MovingAverageLine } from './indicators';
import { RANGE_PRESETS, type RangePreset } from './daily-chart-range';
import styles from './market-evidence.module.css';

interface Props {
  maLines: (MovingAverageLine & { visible: boolean })[];
  showLevels: boolean;
  hasBars: boolean;
  activeRange: RangePreset['key'] | null;
  onLineChange: (key: MovingAverageLine['key'], visible: boolean) => void;
  onLevelsChange: (visible: boolean) => void;
  onRange: (preset: RangePreset) => void;
}

export function DailyChartControls({
  maLines,
  showLevels,
  hasBars,
  activeRange,
  onLineChange,
  onLevelsChange,
  onRange,
}: Props) {
  return (
    <div className={styles.toolbar}>
      <fieldset>
        <legend className="sr-only">显示参考线</legend>
        <div className={styles.maControls}>
          {maLines.map((line) => (
            <Checkbox
              key={line.key}
              checked={line.visible}
              onChange={(event) => onLineChange(line.key, !!event.target.checked)}
            >
              <span className={styles.maLabel}>
                <span
                  className={styles.maSwatch}
                  style={{ backgroundColor: line.color }}
                  aria-hidden
                />
                {line.label}
              </span>
            </Checkbox>
          ))}
          <Checkbox
            checked={showLevels}
            onChange={(event) => onLevelsChange(!!event.target.checked)}
          >
            <span className={styles.maLabel}>20日高低参考线</span>
          </Checkbox>
        </div>
      </fieldset>
      {hasBars && (
        <div className={styles.rangeGroup} role="group" aria-label="图表时间范围">
          {RANGE_PRESETS.map((preset) => (
            <button
              key={preset.key}
              type="button"
              className={styles.rangeButton}
              aria-pressed={activeRange === preset.key}
              onClick={() => onRange(preset)}
            >
              {preset.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
