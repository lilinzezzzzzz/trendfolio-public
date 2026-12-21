import { useMemo, useState } from 'react';
import type { IntradayTrend } from '@/api/intraday';
import { DataTable } from '@/components/data-table';
import { Chart } from '@/components/charts/chart';

import { fmt, pct, price, range, ratio, yi, periodChange } from './intraday-format';
import { priceChart } from './intraday-chart';
import styles from './intraday.module.css';

export function SessionPath({
  trend,
  day,
}: {
  trend: IntradayTrend;
  day: IntradayTrend['periods'][string];
}) {
  const [minute, setMinute] = useState('');
  const option = useMemo(() => priceChart(trend.path), [trend.path]);
  const point = trend.path.find((p) => p.minute === minute) ?? trend.path.at(-1);
  const movement = point?.vwap && point.close ? (point.close / point.vwap - 1) * 100 : null;
  const order =
    day.high_at && day.low_at
      ? day.high_at === day.low_at
        ? '高低同分钟，先后未知'
        : day.high_at < day.low_at
          ? '先高后低'
          : '先低后高'
      : '时序待核实';
  return (
    <>
      <div className={styles.heading}>
        <h4>开盘至当前 · {range(day)}</h4>
        <span className="meta">
          连续竞价 {trend.path.filter((p) => p.close != null).length}/{trend.path.length} 分钟 ·
          当前半场 {trend.half_minutes} 分钟
        </span>
      </div>
      <div className={styles.stats}>
        <div className={styles.tile}>
          <span>截止收价 · 元</span>
          <strong>{price(day.close)}</strong>
          <span>
            较昨收 {pct(day.from_previous_pct)} · 较开盘 {periodChange(day)}
          </span>
          <span className="meta">
            {trend.previous_gap ?? `昨收 ${price(trend.previous_close)}`} · 开盘 {price(day.open)}
          </span>
        </div>
        <div className={styles.tile}>
          <span>{order} · 首次出现</span>
          <strong>
            高 {price(day.high)} <small>{day.high_at}</small> · 低 {price(day.low)}{' '}
            <small>{day.low_at}</small>
          </strong>
          <span>
            高点回撤 {pct(day.from_high_pct)} · 低点反弹 {pct(day.from_low_pct)}
          </span>
          <span className="meta">
            区间位置{' '}
            {day.high === day.low && day.high != null
              ? '高低相同，不可计算'
              : pct(day.position_pct)}
          </span>
        </div>
        <div className={styles.tile}>
          <span>累计 VWAP · 元</span>
          <strong>{fmt(day.vwap, 5)}</strong>
          <span>
            偏离 {pct(day.deviation_pct)} · 较前分钟 {fmt(day.vwap_delta, 5)}
          </span>
          <span className="meta">
            {yi(day.volume_shares)} 亿份 · {yi(day.amount_cny)} 亿元
          </span>
        </div>
      </div>
      {(day.price_gap || day.volume_gap) && (
        <p role="status">日内路径缺口 · {day.price_gap ?? day.volume_gap}</p>
      )}
      <div className={styles.pathChart}>
        <Chart label="连续竞价分钟收价、累计均价与成交量" option={option} height={310} />
        {point && (
          <div className={styles.controls}>
            <label>
              核对分钟
              <select value={point.minute} onChange={(e) => setMinute(e.target.value)}>
                {trend.path.map((p) => (
                  <option key={p.minute}>{p.minute}</option>
                ))}
              </select>
            </label>
            <span>
              高 {price(point.high)} · 低 {price(point.low)} · 收 {price(point.close)}
            </span>
            <span>
              累计 VWAP {fmt(point.vwap, 5)} · 偏离 {pct(movement)}
            </span>
            <span>
              {fmt(point.volume_shares == null ? null : point.volume_shares / 1e4)} 万份 ·{' '}
              {fmt(point.amount_cny == null ? null : point.amount_cny / 1e4)} 万元
            </span>
          </div>
        )}
      </div>
      {trend.expansions.length > 0 && (
        <details className={styles.details}>
          <summary>日内显著放量 · {trend.expansions.length} 段（5 分钟环比 ≥ 1.80×）</summary>
          <DataTable
            rows={trend.expansions}
            rowKey="end"
            label="日内显著放量段"
            showFooter={false}
            minWidth={625}
            columns={[
              { title: '窗口', rowHeader: true, sticky: true, cell: range },
              { title: '成交量（亿份）', cell: (r) => yi(r.volume_shares) },
              { title: '环比', cell: (r) => ratio(r.local_ratio) },
              { title: '涨跌（基点）', cell: (r) => fmt(r.change_bp) },
              { title: '收价', cell: (r) => price(r.close) },
              { title: '当时累计 VWAP', cell: (r) => fmt(r.vwap, 5) },
            ]}
          />
        </details>
      )}
    </>
  );
}
