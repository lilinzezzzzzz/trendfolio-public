import { Tabs, TabPane } from '@douyinfe/semi-ui';
import { useMemo, useState } from 'react';

import type { ResearchSnapshot, Trend } from '@/api/types';
import { EmptyState } from '@/components/query-state';
import { Chart, type ChartZoomRequest } from '@/components/charts/chart';
import { marketTimestamp } from '@/lib/format';

import {
  getMovingAverageLines,
  standardMovingAverages,
  type MovingAverageLine,
} from './indicators';
import { formatDailyPrice, formatDailyQuantity } from '../format';
import { createPriceChartOptions, createVolumeChartOptions } from './chart-options';
import { DailyChartControls } from './daily-chart-controls';
import { dailyRange, type RangePreset } from './daily-chart-range';
import { KeyLevelTable } from './key-level-table';
import styles from './market-evidence.module.css';

const defaultLines = standardMovingAverages
  .filter((line) => line.defaultVisible)
  .map((line) => line.label)
  .join('/');
const optionalLines = standardMovingAverages
  .filter((line) => !line.defaultVisible)
  .map((line) => line.label)
  .join('/');

function metric(trend: Trend, key: string): number | null {
  const value = trend.metrics[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

export function MarketEvidence({ snapshot }: { snapshot: ResearchSnapshot }) {
  const [visibility, setVisibility] = useState<Partial<Record<MovingAverageLine['key'], boolean>>>(
    {},
  );
  const [showLevels, setShowLevels] = useState(true);
  const [rangeState, setRangeState] = useState<{
    revision: string;
    preset: RangePreset['key'] | null;
    zoom: ChartZoomRequest | null;
  }>({ revision: snapshot.revision, preset: null, zoom: null });
  const activeRange = rangeState.revision === snapshot.revision ? rangeState.preset : null;
  const zoomRequest = rangeState.revision === snapshot.revision ? rangeState.zoom : null;

  const parameters = snapshot.trend.strategy_parameters;
  const maLines = useMemo(
    () =>
      getMovingAverageLines(parameters).map((line) => ({
        ...line,
        visible: visibility[line.key] ?? line.defaultVisible,
      })),
    [parameters, visibility],
  );
  const rows = snapshot.bars;
  const trend = snapshot.trend;
  const keyLevels = trend.key_levels;
  const option = useMemo(
    () =>
      createPriceChartOptions(
        rows,
        maLines.filter((line) => line.visible),
        keyLevels,
        showLevels,
      ),
    [rows, keyLevels, showLevels, maLines],
  );
  const volumeOption = useMemo(() => createVolumeChartOptions(rows), [rows]);

  function applyRange(preset: RangePreset) {
    const range = dailyRange(rows.length, preset);
    if (!range) return;
    setRangeState((current) => ({
      revision: snapshot.revision,
      preset: preset.key,
      zoom: { key: (current.zoom?.key ?? 0) + 1, ...range },
    }));
  }

  function clearActiveRange() {
    setRangeState((current) =>
      current.revision !== snapshot.revision || current.preset === null
        ? current
        : { ...current, preset: null },
    );
  }

  const status = trend.market_status;
  return (
    <section aria-label="行情与指标" className="content-stack surface-card">
      <div className={styles.header}>
        <h2>行情与指标</h2>
        <span className="meta">已收盘日线 · 前复权 · 主副图量价联动</span>
      </div>
      <Tabs
        type="button"
        defaultActiveKey="price"
        keepDOM={false}
        preventScroll
        className="content-tabs"
      >
        <TabPane itemKey="price" tab="日线与均线">
          <div className="content-stack">
            <DailyChartControls
              maLines={maLines}
              showLevels={showLevels}
              hasBars={rows.length > 0}
              activeRange={activeRange}
              onLineChange={(key, visible) =>
                setVisibility((current) => ({ ...current, [key]: visible }))
              }
              onLevelsChange={setShowLevels}
              onRange={applyRange}
            />
            {rows.length ? (
              <div className={styles.chartFrame}>
                <Chart
                  key={snapshot.revision}
                  option={option}
                  height={440}
                  zoomRequest={zoomRequest}
                  onUserZoom={clearActiveRange}
                />
              </div>
            ) : (
              <EmptyState>暂无已收盘行情，请使用上方的「更新行情」。</EmptyState>
            )}
            <div className={styles.tickerStrip}>
              {maLines.map((line) => (
                <span key={line.key} className={styles.tickerItem}>
                  <span
                    className={styles.maSwatch}
                    style={{ backgroundColor: line.color }}
                    aria-hidden
                  />
                  <span>{line.label}</span>
                  <strong className="emphasis">{formatDailyPrice(metric(trend, line.key))}</strong>
                </span>
              ))}
            </div>
            <details className="disclosure meta">
              <summary>均线与价格口径</summary>
              <p>
                默认显示 {defaultLines}，{optionalLines}{' '}
                可按需开启。下方副图同步展示当日涨跌着色的成交量与 20 日均量。趋势分类使用 MA
                {parameters.fast_ma_window}/MA{parameters.slow_ma_window}
                ；样本不足时不绘制对应均线。图中虚线为截至 {trend.data_as_of ?? '所示日期'}{' '}
                的20日区间，随窗口更新。
              </p>
            </details>
          </div>
        </TabPane>
        <TabPane itemKey="volume" tab="成交量">
          <div className="content-stack">
            {rows.length ? (
              <div className={styles.chartFrame}>
                <Chart key={snapshot.revision} option={volumeOption} height={340} />
              </div>
            ) : (
              <EmptyState>暂无已收盘成交量</EmptyState>
            )}
            <div className={styles.tickerStrip}>
              <span className={styles.tickerItem}>
                <span>最近已收盘日成交量</span>
                <strong className="emphasis">{formatDailyQuantity(metric(trend, 'volume'))}</strong>
              </span>
              <span className={styles.tickerItem}>
                <span>此前20日均量</span>
                <strong className="emphasis">
                  {formatDailyQuantity(metric(trend, 'volume_mean20_prior'))}
                </strong>
              </span>
              <span className={styles.tickerItem}>
                <span>相对均量</span>
                <strong className="emphasis">
                  {metric(trend, 'volume_ratio20') == null
                    ? '不可计算'
                    : `${metric(trend, 'volume_ratio20')?.toFixed(2)}倍`}
                </strong>
              </span>
            </div>
            <p className="meta">
              {trend.indicator_contract.volume_reference}。{trend.indicator_contract.volume_unit}
              。未收盘价格和半日成交量不混入本图。
            </p>
          </div>
        </TabPane>
        <TabPane itemKey="levels" tab="关键高低点">
          <KeyLevelTable levels={keyLevels} basis={trend.indicator_contract.level_basis} />
        </TabPane>
      </Tabs>
      <p className={`meta break-text ${styles.footerMeta}`}>
        行情截至 {trend.data_as_of ?? '暂无'} · 来源 {status.source ?? '未提供'} ·
        采集时间（北京时间）{marketTimestamp(status.fetched_at)}
      </p>
    </section>
  );
}
