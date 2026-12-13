import type { EChartsOption } from 'echarts';
import { useMemo, useState } from 'react';
import type { IntradayReport } from '@/api/intraday';
import { DataTable } from '@/components/data-table';
import { Chart } from './chart';
import { fmt, range, yi } from './intraday-format';
import styles from './intraday.module.css';

type Trend = NonNullable<IntradayReport['trend']>;
type Period = Trend['periods'][string];
type PriceRow = Period & { label: string };
const pct = (v?: number | null) => fmt(v, 2, '%');
const price = (v?: number | null) => fmt(v, 3);
const change = (row: Period) => pct(row.change_bp == null ? null : row.change_bp / 100);

function priceChart(path: Trend['path']): EChartsOption {
  const points = path.flatMap((p) => (p.minute === '13:01' ? [null, p] : [p]));
  const labels = points.map((p) => p?.minute ?? '午休');
  return {
    animation: false,
    legend: {
      top: 0,
      data: ['收价', '累计 VWAP', '成交量（万份）'],
      textStyle: { fontSize: 11, color: '#64748b' },
    },
    grid: [
      { left: 52, right: 16, top: 52, height: 150 },
      { left: 52, right: 16, top: 222, height: 52 },
    ],
    tooltip: { trigger: 'axis', confine: true },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    xAxis: [0, 1].map((gridIndex) => ({
      type: 'category',
      gridIndex,
      data: labels,
      axisLabel: { show: gridIndex === 1, hideOverlap: true },
      axisTick: { show: false },
    })),
    yAxis: [0, 1].map((gridIndex) => ({
      type: 'value',
      gridIndex,
      scale: gridIndex === 0,
      splitNumber: gridIndex === 0 ? 4 : 2,
      axisLabel: { fontSize: 10 },
      splitLine: { lineStyle: { color: '#94a3b82b' } },
    })),
    series: [
      {
        type: 'line',
        name: '收价',
        showSymbol: false,
        itemStyle: { color: '#3566e6' },
        lineStyle: { width: 2 },
        data: points.map((p) => p?.close ?? null),
      },
      {
        type: 'line',
        name: '累计 VWAP',
        showSymbol: false,
        itemStyle: { color: '#d97706' },
        lineStyle: { width: 1.6 },
        data: points.map((p) => (p?.vwap == null ? null : Number(p.vwap.toFixed(5)))),
      },
      {
        type: 'bar',
        name: '成交量（万份）',
        xAxisIndex: 1,
        yAxisIndex: 1,
        itemStyle: { color: '#6999cd' },
        data: points.map((p) => (p?.volume_shares == null ? null : p.volume_shares / 1e4)),
      },
    ],
  };
}

function SessionPath({ trend, day }: { trend: Trend; day: Period }) {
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
            较昨收 {pct(day.from_previous_pct)} · 较开盘 {change(day)}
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
              { title: '窗口', rowHeader: true, cell: range },
              { title: '成交量（亿份）', cell: (r) => yi(r.volume_shares) },
              { title: '环比', cell: (r) => fmt(r.local_ratio, 2, '×') },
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

function periodRows(trend: Trend, labels: Record<string, string>): PriceRow[] {
  return Object.entries(labels).flatMap(([key, label]) => {
    const period = trend.periods[key];
    return period ? [{ ...period, label }] : [];
  });
}

function PeriodName({ row }: { row: PriceRow }) {
  return (
    <>
      {row.label}
      <div className="meta">{range(row)}</div>
    </>
  );
}

function PriceTable({ rows }: { rows: PriceRow[] }) {
  return (
    <DataTable
      label="分时量价与均价"
      rowKey="label"
      rows={rows}
      showFooter={false}
      minWidth={890}
      columns={[
        { title: '窗口', rowHeader: true, cell: (r) => <PeriodName row={r} /> },
        {
          title: '起价 / 收价',
          cell: (r) => (
            <>
              {price(r.p0)} / {price(r.close)}
              <div className="meta">
                {r.prior_minute ? r.prior_minute + ' 收' : r.start + ' 开'}
              </div>
            </>
          ),
        },
        { title: '涨跌幅', cell: (r) => r.price_gap ?? change(r) },
        { title: '高 / 低', cell: (r) => price(r.high) + ' / ' + price(r.low) },
        {
          title: '量 / 额（亿）',
          cell: (r) => r.volume_gap ?? yi(r.volume_shares) + ' / ' + yi(r.amount_cny),
        },
        {
          title: 'VWAP · 偏离',
          cell: (r) => (
            <>
              {fmt(r.vwap, 5)}
              <div className="meta">{pct(r.deviation_pct)}</div>
            </>
          ),
        },
        {
          title: '环比前窗',
          cell: (r) => r.local_gap ?? [fmt(r.local_ratio, 2, '×'), r.local_label].join(' '),
        },
        {
          title: '昨日同窗',
          cell: (r) =>
            r.yesterday_gap ?? [fmt(r.yesterday_ratio, 2, '×'), r.yesterday_label].join(' '),
        },
      ]}
    />
  );
}

function PushTable({ rows }: { rows: PriceRow[] }) {
  return (
    <DataTable
      label="买卖盘推动能力"
      rowKey="label"
      rows={rows}
      showFooter={false}
      minWidth={880}
      columns={[
        { title: '窗口', rowHeader: true, cell: (r) => <PeriodName row={r} /> },
        { title: '涨跌（基点）', cell: (r) => fmt(r.change_bp) },
        {
          title: '主动买 / 卖（亿元）',
          cell: (r) => r.flow_gap ?? yi(r.buy_cny) + ' / ' + yi(r.sell_cny),
        },
        { title: '中性 / 净额', cell: (r) => yi(r.neutral_cny) + ' / ' + yi(r.net_amount_cny) },
        { title: '买占比', cell: (r) => pct(r.buy_ratio_pct) },
        { title: '总额口径', cell: (r) => fmt(r.bp_per_100m_cny) },
        { title: '买盘推动', cell: (r) => r.buy_gap ?? fmt(r.buy_bp_per_100m_cny) },
        { title: '卖盘推动', cell: (r) => r.sell_gap ?? fmt(r.sell_bp_per_100m_cny) },
      ]}
    />
  );
}

export function TrendOverview({ trend }: { trend: Trend }) {
  const day = trend.periods.since_open;
  const rows = periodRows(trend, {
    since_open: '开盘累计',
    morning: '上午',
    afternoon: '午后',
    '60m': '60m',
    '30m': '30m',
    '15m': '15m',
    '5m': '5m',
  });
  const quarters = periodRows(trend, {
    quarter_1: '第 1 段',
    quarter_2: '第 2 段',
    quarter_3: '第 3 段',
    quarter_4: '第 4 段',
  });
  return (
    <>
      {day && <SessionPath trend={trend} day={day} />}
      <h4>分时量价 · 价格为元，量为亿份，额为亿元</h4>
      <PriceTable rows={rows} />
      <h4>买卖盘推动能力 · 基点/亿元</h4>
      <PushTable rows={rows} />
      <p className="meta">
        通达信聚合分笔按方向估算。总额与买盘用同窗涨跌基点分别除以成交总额、主动买额，卖盘用反向涨跌基点除以主动卖额。三项共享价格变化，仅描述同期表现。
      </p>
      <h4>最近 60 分钟 · 四段相邻 15 分钟</h4>
      {quarters.length === 4 ? (
        <DataTable
          label="最近60分钟四段明细"
          rows={quarters}
          rowKey="label"
          showFooter={false}
          minWidth={880}
          columns={[
            { title: '时段', rowHeader: true, cell: range },
            {
              title: '高 / 低（元）',
              cell: (r) => r.price_gap ?? price(r.high) + ' / ' + price(r.low),
            },
            { title: '收价', cell: (r) => price(r.close) },
            { title: '涨跌幅', cell: change },
            {
              title: '主动买 / 卖（亿元）',
              cell: (r) => r.flow_gap ?? yi(r.buy_cny) + ' / ' + yi(r.sell_cny),
            },
            { title: '净额（亿元）', cell: (r) => yi(r.net_amount_cny) },
            { title: '买占比', cell: (r) => pct(r.buy_ratio_pct) },
            {
              title: '买 / 卖推动',
              cell: (r) =>
                [
                  r.buy_gap ?? fmt(r.buy_bp_per_100m_cny),
                  r.sell_gap ?? fmt(r.sell_bp_per_100m_cny),
                ].join(' / '),
            },
          ]}
        />
      ) : (
        <p className="meta">
          当前半场仅 {trend.half_minutes} 分钟。满 60 分钟后可查看四段明细，午休前后分开计算。
        </p>
      )}
    </>
  );
}
