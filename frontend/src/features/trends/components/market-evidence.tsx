import { Checkbox, Tabs, TabPane } from '@douyinfe/semi-ui';
import { useMemo, useState } from 'react';

import type { KeyLevel, ResearchSnapshot, Trend } from '@/api/types';
import { DataTable, type Column } from '@/components/data-table';
import { EmptyState } from '@/components/query-state';
import { Chart } from '@/features/trends/components/chart';
import {
  getMovingAverageLines,
  createPriceChartOptions,
  createVolumeChartOptions,
  type MAName,
} from '@/features/trends/components/chart-options';
import { marketTimestamp } from '@/lib/format';

const numberFormat = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const price = (value: number | null) => (value == null ? '样本不足' : value.toFixed(4));
const percent = (value: number | null) =>
  value == null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(2)}%`;
const quantity = (value: number | null) =>
  value == null ? '样本不足' : numberFormat.format(value);
function metric(trend: Trend, key: string): number | null {
  const value = trend.metrics[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

export function MarketEvidence({ snapshot }: { snapshot: ResearchSnapshot }) {
  const [visibleMA, setVisibleMA] = useState<Partial<Record<MAName, boolean>>>({
    ma5: true,
    ma10: true,
    ma20: true,
    ma30: false,
    ma60: false,
  });
  const [showLevels, setShowLevels] = useState(true);
  const parameters = snapshot.trend.strategy_parameters;
  const maLines = useMemo(() => getMovingAverageLines(parameters), [parameters]);
  const rows = snapshot.bars;
  const trend = snapshot.trend;
  const keyLevels = trend.key_levels;
  const option = useMemo(
    () =>
      createPriceChartOptions(
        rows,
        maLines.filter((line) => visibleMA[line.key] ?? true),
        keyLevels,
        showLevels,
      ),
    [rows, keyLevels, visibleMA, showLevels, maLines],
  );
  const volumeOption = useMemo(() => createVolumeChartOptions(rows), [rows]);
  const levelColumns: Column<KeyLevel>[] = [
    {
      title: '观察窗口',
      rowHeader: true,
      cell: (row) => (
        <span>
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
        <span>
          {price(row.high)}
          <small className="cell-note">{row.high_date ?? '—'}</small>
        </span>
      ),
    },
    { title: '距最高价', cell: (row) => percent(row.distance_high_pct) },
    {
      title: '区间最低价',
      cell: (row) => (
        <span>
          {price(row.low)}
          <small className="cell-note">{row.low_date ?? '—'}</small>
        </span>
      ),
    },
    { title: '距最低价', cell: (row) => percent(row.distance_low_pct) },
  ];
  const status = trend.market_status;
  return (
    <section aria-label="行情与指标" className="content-stack">
      <p className="meta">已收盘日线 · 前复权</p>
      <Tabs defaultActiveKey="price" keepDOM={false} preventScroll className="content-tabs">
        <TabPane itemKey="price" tab="日线与均线">
          <div className="content-stack">
            <fieldset>
              <legend className="sr-only">显示参考线</legend>
              <div className="chart-controls">
                {maLines.map((line) => (
                  <Checkbox
                    key={line.key}
                    checked={visibleMA[line.key] ?? true}
                    onChange={(event) =>
                      setVisibleMA((current) => ({ ...current, [line.key]: event.target.checked }))
                    }
                  >
                    <span style={{ color: line.color }}>{line.label}</span>
                  </Checkbox>
                ))}
                <Checkbox
                  checked={showLevels}
                  onChange={(event) => setShowLevels(!!event.target.checked)}
                >
                  20日高低参考线
                </Checkbox>
              </div>
            </fieldset>
            {rows.length ? (
              <Chart key={snapshot.revision} option={option} height={390} />
            ) : (
              <EmptyState>暂无已收盘行情，请使用上方的「更新行情」。</EmptyState>
            )}
            <div className="metadata">
              {maLines.map((line) => (
                <span key={line.key}>
                  {line.label}{' '}
                  <strong className="emphasis">{price(metric(trend, line.key))}</strong>
                </span>
              ))}
            </div>
            <details className="disclosure meta">
              <summary>均线与价格口径</summary>
              <p>
                默认显示 MA5/MA10/MA20，MA30/MA60 可按需开启。趋势分类使用 MA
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
              <Chart key={snapshot.revision} option={volumeOption} height={320} />
            ) : (
              <EmptyState>暂无已收盘成交量</EmptyState>
            )}
            <div className="metadata">
              <span>
                最近已收盘日成交量{' '}
                <strong className="emphasis">{quantity(metric(trend, 'volume'))}</strong>
              </span>
              <span>
                此前20日均量{' '}
                <strong className="emphasis">
                  {quantity(metric(trend, 'volume_mean20_prior'))}
                </strong>
              </span>
              <span>
                相对均量{' '}
                {metric(trend, 'volume_ratio20') == null
                  ? '不可计算'
                  : `${metric(trend, 'volume_ratio20')?.toFixed(2)}倍`}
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
      <p className="meta break-text">
        行情截至 {trend.data_as_of ?? '暂无'} · 来源 {status.source ?? '未提供'} ·
        采集时间（北京时间）{marketTimestamp(status.fetched_at)}
      </p>
    </section>
  );
}
