import { useState } from 'react';

import type { IntradayArchive, IntradayReport } from '@/api/intraday';
import { DataTable } from '@/components/data-table';
import { marketTimestamp } from '@/lib/format';

import styles from './intraday.module.css';

type Period = IntradayReport['windows'][string]['periods'][string];
function fmt(v: number | null | undefined, digits = 2, suffix = '') {
  if (v == null) return '—';
  const rounded = v.toFixed(digits);
  if (v !== 0 && Number(rounded) === 0) {
    return v.toPrecision(2) + suffix;
  }
  return rounded + suffix;
}
const yi = (v: number | null | undefined) => fmt(v == null ? null : v / 1e8);
const range = (row: { start?: string | null; end?: string | null }) =>
  row.start ? `${row.start}–${row.end}` : '—';

function Distribution({ period, size }: { period?: Period; size: number }) {
  if (!period) return '—';
  return (
    <>
      <strong>
        {fmt(period.relative_volume, 2, '×')} · {fmt(period.percentile_pct, 1, '%')}
      </strong>
      <div className="meta">
        {period.valid_count}/{size} 日 · 中位 {yi(period.median_volume_shares)} ·{' '}
        {period.relative_volume_label}
      </div>
      {period.reason && <div>{period.reason}</div>}
      {period.calendar_shortfall > 0 && <div>日历少 {period.calendar_shortfall} 日</div>}
    </>
  );
}

export function Metrics({ report }: { report: IntradayReport }) {
  const [selection, setSelection] = useState('5m');
  const rows = ['5m', '15m', '30m', 'since_open'].map((key) => ({ key, ...report.windows[key] }));
  const latest = report.phases.at(-1);
  const samples = Object.entries(report.windows[selection]?.samples ?? {}).map(([day, sample]) => ({
    day,
    ...sample,
  }));
  return (
    <div className="content-stack">
      <div className={styles.heading}>
        <h3>
          {report.symbol} · {report.trade_date} 截至 {report.cutoff}
        </h3>
        <span className="meta">
          {report.evidence_mode} · {marketTimestamp(report.generated_at)} 生成
        </span>
      </div>
      {report.gaps.length > 0 && <p role="status">部分数据待核实 · {report.gaps.join('；')}</p>}
      <h4>同窗成交量 · 亿份</h4>
      <DataTable
        label="历史同窗成交量"
        rows={rows}
        rowKey="key"
        showFooter={false}
        minWidth={660}
        columns={[
          {
            title: '窗口',
            rowHeader: true,
            cell: (r) => (
              <>
                {r.key === 'since_open' ? '开盘累计' : r.key}
                <div className="meta">{r.start_minute && r.start_minute + '–' + r.end_minute}</div>
              </>
            ),
          },
          {
            title: '当日',
            cell: (r) => r.reason ?? r.current?.reason ?? yi(r.current?.volume_shares),
          },
          ...[5, 20].map((size) => ({
            title: `前 ${size} 日 · 倍数 / 分位`,
            cell: (r: (typeof rows)[number]) => (
              <Distribution period={r.periods?.[size + 'd']} size={size} />
            ),
          })),
        ]}
      />
      <details className={styles.details}>
        <summary>核对样本与缺口</summary>
        <label>
          查看窗口{' '}
          <select value={selection} onChange={(e) => setSelection(e.target.value)}>
            {rows.map((r) => (
              <option key={r.key} value={r.key}>
                {r.key === 'since_open' ? '开盘累计' : r.key}
              </option>
            ))}
          </select>
        </label>
        <DataTable
          label="同窗逐日样本"
          rows={samples}
          rowKey="day"
          pageSize={20}
          columns={[
            { title: '交易日', accessor: 'day', rowHeader: true },
            { title: '成交量（份）', cell: (r) => r.volume_shares?.toLocaleString('zh-CN') ?? '—' },
            {
              title: '缺口',
              cell: (r) => [r.reason, r.missing?.join('、')].filter(Boolean).join(' · ') || '—',
            },
          ]}
        />
      </details>
      <h4>价格变化 · 相邻等长窗口</h4>
      <DataTable
        label="价格变化"
        rows={report.motion}
        rowKey="minutes"
        showFooter={false}
        minWidth={660}
        columns={[
          { title: '窗口', cell: (r) => r.minutes + 'm · ' + range(r), rowHeader: true },
          { title: '速度（基点/分钟）', cell: (r) => r.reason ?? fmt(r.speed) },
          { title: '加速度（基点/分钟²）', cell: (r) => r.acceleration_gap ?? fmt(r.acceleration) },
          { title: '基点/亿元', cell: (r) => fmt(r.bp_per_100m_cny) },
        ]}
      />
      <h4>连续量能 · 半场开盘起每 5 分钟</h4>
      <p>
        {latest
          ? `${range(latest)} · ${latest.reason ?? latest.level ?? '前三窗基准不足'}${latest.high_pullback ? ' · 高量缩量' : ''} · 基准 ${yi(latest.baseline_shares)} 亿份 · 相对基准 ${fmt(latest.baseline_ratio, 2, '×')}`
          : '本半场尚无完整 5 分钟窗'}
      </p>
      {latest && (
        <details className={styles.details}>
          <summary>查看连续窗口与固定基准</summary>
          <DataTable
            label="连续五分钟量能"
            rows={[...report.phases].reverse()}
            rowKey="end"
            minWidth={850}
            columns={[
              { title: '窗口', cell: range, rowHeader: true },
              { title: '亿份', cell: (r) => yi(r.volume_shares) },
              {
                title: '环比',
                cell: (r) => [fmt(r.local_ratio, 2, '×'), r.local_label, r.sequence].join(' '),
              },
              {
                title: '较昨日',
                cell: (r) =>
                  r.yesterday_gap ?? [fmt(r.yesterday_ratio, 2, '×'), r.yesterday_label].join(' '),
              },
              { title: '基准（亿份）', cell: (r) => yi(r.baseline_shares) },
              { title: '相对基准', cell: (r) => fmt(r.baseline_ratio, 2, '×') },
              {
                title: '水平',
                cell: (r) =>
                  r.reason ??
                  [
                    r.level ?? '基准不足',
                    r.streak ? r.streak + ' 窗' : '',
                    r.high_pullback ? '高量缩量' : '',
                  ].join(' '),
              },
            ]}
          />
        </details>
      )}
      <h4>相邻三段主动成交 · 亿元</h4>
      <DataTable
        label="相邻主动成交"
        rows={report.flows}
        rowKey="end"
        minWidth={565}
        empty="本半场暂无完整分段"
        showFooter={false}
        columns={[
          { title: '5 分钟窗', cell: range, rowHeader: true },
          { title: '主动买', cell: (r) => yi(r.buy_cny) },
          { title: '主动卖', cell: (r) => yi(r.sell_cny) },
          { title: '买占比', cell: (r) => r.reason ?? fmt(r.buy_ratio_pct, 2, '%') },
          { title: '净额', cell: (r) => yi(r.net_amount_cny) },
        ]}
      />
      <p className="meta">
        按通达信聚合分笔方向估算，买占比仅计已分类买卖额。三段从截止分钟倒推，不跨午休。
      </p>
      <h4>历史分价 · 连续竞价成交密集区</h4>
      <div className={styles.grid}>
        {report.profiles.map((p) => (
          <div key={p.days} className={styles.tile}>
            <strong>
              前 {p.days} 日 · {p.valid_count}/{p.days} 日有效
            </strong>
            <span>峰值价 POC {fmt(p.poc_price, 3, ' 元')}</span>
            <span>
              70% 密集区
              {p.value_area_low != null
                ? fmt(p.value_area_low, 3) + '–' + fmt(p.value_area_high, 3) + ' 元'
                : '待核实'}
            </span>
            <span className="meta">
              {p.sessions[0]} 至 {p.sessions.at(-1)} · 覆盖 {fmt(p.value_area_coverage_pct, 2, '%')}
            </span>
            {p.sessions.length < p.days && <span>交易日历不足 {p.days} 日</span>}
            {Object.keys(p.gaps).length > 0 && (
              <details>
                <summary>分笔缺口</summary>
                {Object.entries(p.gaps).map(([d, g]) => (
                  <div key={d}>
                    {d} · {g}
                  </div>
                ))}
              </details>
            )}
          </div>
        ))}
      </div>
      <details className={styles.details}>
        <summary>来源和证据版本</summary>
        <p>
          未复权分钟 · {report.source}。历史分价按通达信各价位成交份数跨日合并。量能分层为试行阈值。
        </p>
        <p>主证据 {report.request_id}</p>
        <p>上下文 {report.context_version}</p>
      </details>
    </div>
  );
}

export function Quotes({ quotes, cutoff }: { quotes: IntradayArchive['quotes']; cutoff: string }) {
  const [stamp, setStamp] = useState('');
  const time = (s: string) => s.slice(11, 19);
  const exact = quotes.find((q) => time(q.quote_time) === cutoff + ':00');
  const point = stamp ? quotes.find((q) => q.quote_time === stamp) : cutoff ? exact : quotes.at(-1);
  const first = quotes.at(0);
  const last = quotes.at(-1);
  if (!first || !last) return <p>当日没有可核实的盘口或 IOPV 快照</p>;
  return (
    <div className="content-stack">
      <div className={styles.heading}>
        <label>
          实际报价时点{' '}
          <select value={point?.quote_time ?? ''} onChange={(e) => setStamp(e.target.value)}>
            <option value="" disabled>
              选择实际时点
            </option>
            {quotes.map((q) => (
              <option key={q.quote_time} value={q.quote_time}>
                {time(q.quote_time)}
              </option>
            ))}
          </select>
        </label>
        <span className="meta">
          {first.source} · 当日 {quotes.length} 个时点 · {time(first.quote_time)}–
          {time(last.quote_time)}
        </span>
      </div>
      {cutoff && !exact && <p>{cutoff}:00 无快照。可单独选择已留存的实际时点回放。</p>}
      {point && <OrderBook point={point} />}
    </div>
  );
}

function OrderBook({ point }: { point: IntradayArchive['quotes'][number] }) {
  const book = Array.from({ length: 5 }, (_, i) => ({
    level: i + 1,
    bid: point.bids[i],
    ask: point.asks[i],
  }));
  return (
    <div className="content-stack">
      <span className="meta">
        报价 {marketTimestamp(point.quote_time)} · 取得 {marketTimestamp(point.fetched_at)}
      </span>
      <div className={styles.grid}>
        <div className={styles.tile}>
          <strong>市价 {fmt(point.price, 3, ' 元')}</strong>
          <span>
            IOPV {fmt(point.iopv, 4)} · 折溢价 {fmt(point.premium_pct, 3, '%')}
          </span>
        </div>
        <div className={styles.tile}>
          <strong>委比 {fmt(point.order_book_imbalance_pct, 2, '%')}</strong>
          <span>
            买盘 {fmt(point.bid_total_lots, 0, ' 手')} · 卖盘 {fmt(point.ask_total_lots, 0, ' 手')}
          </span>
        </div>
      </div>
      <DataTable
        label="五档盘口回放"
        rows={book}
        rowKey="level"
        minWidth={445}
        showFooter={false}
        columns={[
          { title: '档位', accessor: 'level', rowHeader: true },
          { title: '买价', cell: (r) => fmt(r.bid?.price, 3) },
          { title: '买量（手）', cell: (r) => fmt(r.bid?.lots, 0) },
          { title: '卖价', cell: (r) => fmt(r.ask?.price, 3) },
          { title: '卖量（手）', cell: (r) => fmt(r.ask?.lots, 0) },
        ]}
      />
    </div>
  );
}
