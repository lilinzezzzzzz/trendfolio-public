import { useState } from 'react';

import type { IntradayArchive } from '@/api/intraday';
import { DataTable } from '@/components/data-table';
import { marketTimestamp } from '@/lib/format';

import { exactQuote } from './intraday-session';
import { fmt, pct, price } from './intraday-format';
import styles from './intraday.module.css';

export function Quotes({ quotes, cutoff }: { quotes: IntradayArchive['quotes']; cutoff: string }) {
  const [stamp, setStamp] = useState('');
  const time = (s: string) => s.slice(11).split(/[+Z-]/)[0];
  const exact = quotes.find((q) => exactQuote(q.quote_time, cutoff));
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
          <strong>委比 {pct(point.order_book_imbalance_pct)}</strong>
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
          { title: '买价', cell: (r) => price(r.bid?.price) },
          { title: '买量（手）', cell: (r) => fmt(r.bid?.lots, 0) },
          { title: '卖价', cell: (r) => price(r.ask?.price) },
          { title: '卖量（手）', cell: (r) => fmt(r.ask?.lots, 0) },
        ]}
      />
    </div>
  );
}
