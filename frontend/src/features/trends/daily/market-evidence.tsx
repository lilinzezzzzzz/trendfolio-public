import { Checkbox, Tabs, TabPane } from '@douyinfe/semi-ui';
import { useMemo, useState } from 'react';

import type { KeyLevel, ResearchSnapshot, Trend } from '@/api/types';
import { DataTable, type Column } from '@/components/data-table';
import { EmptyState } from '@/components/query-state';
import { Chart, type ChartZoomRequest } from '@/components/charts/chart';
import { formatSignedPercent, marketTimestamp } from '@/lib/format';

import {
  getMovingAverageLines,
  standardMovingAverages,
  type MovingAverageLine,
} from './indicators';
import { formatDailyPrice, formatDailyQuantity } from '../format';
import { createPriceChartOptions, createVolumeChartOptions } from './chart-options';
import styles from './market-evidence.module.css';

const defaultLines = standardMovingAverages
  .filter((line) => line.defaultVisible)
  .map((line) => line.label)
  .join('/');
const optionalLines = standardMovingAverages
  .filter((line) => !line.defaultVisible)
  .map((line) => line.label)
  .join('/');

const RANGE_PRESETS = [
  { key: '1m', label: '近1月', bars: 22 },
  { key: '3m', label: '近3月', bars: 66 },
  { key: '6m', label: '近6月', bars: 132 },
  { key: '1y', label: '近1年', bars: 250 },
  { key: 'all', label: '全部', bars: null },
] as const;

type RangePresetKey = (typeof RANGE_PRESETS)[number]['key'];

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
    preset: RangePresetKey | null;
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

  function applyRange(preset: (typeof RANGE_PRESETS)[number]) {
    if (!rows.length) return;
    const endValue = rows.length - 1;
    const startValue = preset.bars === null ? 0 : Math.max(0, rows.length - preset.bars);
    setRangeState((current) => ({
      revision: snapshot.revision,
      preset: preset.key,
      zoom: { key: (current.zoom?.key ?? 0) + 1, startValue, endValue },
    }));
  }

  function clearActiveRange() {
    setRangeState((current) =>
      current.preset === null ? current : { ...current, revision: snapshot.revision, preset: null },
    );
  }

  const levelColumns: Column<KeyLevel>[] = [
    {
      title: '观察窗口',
      rowHeader: true,
      cell: (row) => (
        <span className="cell-nowrap">
          {row.window}个交易日
          {row.sample_count < row.window && (
            <small className="cell-note">现有{row.sample_count}日</small>
          )}
        </span>
      ),
    },
    {
      title: '区间最高价',
      cell: (row) => (
        <span className="cell-nowrap">
          <strong>{formatDailyPrice(row.high)}</strong>
          <small className="cell-note">{row.high_date ?? '—'}</small>
        </span>
      ),
    },
    {
      title: '距最高价',
      cell: (row) => (
        <span className="cell-nowrap emphasis">{formatSignedPercent(row.distance_high_pct)}</span>
      ),
    },
    {
      title: '区间最低价',
      cell: (row) => (
        <span className="cell-nowrap">
          <strong>{formatDailyPrice(row.low)}</strong>
          <small className="cell-note">{row.low_date ?? '—'}</small>
        </span>
      ),
    },
    {
      title: '距最低价',
      cell: (row) => (
        <span className="cell-nowrap emphasis">{formatSignedPercent(row.distance_low_pct)}</span>
      ),
    },
  ];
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
            <div className={styles.toolbar}>
              <fieldset>
                <legend className="sr-only">显示参考线</legend>
                <div className={styles.maControls}>
                  {maLines.map((line) => (
                    <Checkbox
                      key={line.key}
                      checked={line.visible}
                      onChange={(event) =>
                        setVisibility((current) => ({
                          ...current,
                          [line.key]: event.target.checked,
                        }))
                      }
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
                    onChange={(event) => setShowLevels(!!event.target.checked)}
                  >
                    <span className={styles.maLabel}>20日高低参考线</span>
                  </Checkbox>
                </div>
              </fieldset>
              {rows.length > 0 && (
                <div className={styles.rangeGroup} role="group" aria-label="图表时间范围">
                  {RANGE_PRESETS.map((preset) => (
                    <button
                      key={preset.key}
                      type="button"
                      className={styles.rangeButton}
                      aria-pressed={activeRange === preset.key}
                      onClick={() => applyRange(preset)}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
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
          <div className="content-stack">
            <DataTable
              label="关键高低点表"
              rows={trend.key_levels}
              rowKey="window"
              columns={levelColumns}
            />
            <p className="meta">
              {trend.indicator_contract.level_basis}
              。距离按最新已收盘价相对该位置计算；不代表已经确认的支撑、阻力或止损指令。
            </p>
          </div>
        </TabPane>
      </Tabs>
      <p className={`meta break-text ${styles.footerMeta}`}>
        行情截至 {trend.data_as_of ?? '暂无'} · 来源 {status.source ?? '未提供'} ·
        采集时间（北京时间）{marketTimestamp(status.fetched_at)}
      </p>
    </section>
  );
}
