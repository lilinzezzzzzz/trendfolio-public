import { useState } from 'react';

import type { IntradayReport } from '@/api/intraday';
import { DataTable } from '@/components/data-table';

import { fmt, ratio, yi } from './intraday-format';
import styles from './intraday.module.css';

type Period = IntradayReport['windows'][string]['periods'][string];

function Distribution({ period, size }: { period?: Period; size: number }) {
  if (!period) return '—';
  return (
    <>
      <strong>
        {ratio(period.relative_volume)} · {fmt(period.percentile_pct, 1, '%')}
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

export function VolumeWindows({ windows }: { windows: IntradayReport['windows'] }) {
  const [selection, setSelection] = useState('5m');
  const rows = ['5m', '15m', '30m', '60m', 'since_open'].flatMap((key) => {
    const data = windows[key];
    return data ? [{ key, ...data }] : [];
  });
  const selected = rows.find((row) => row.key === selection) ?? rows[0];
  const samples = Object.entries(selected?.samples ?? {}).map(([day, sample]) => ({
    day,
    ...sample,
  }));
  return (
    <>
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
            sticky: true,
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
          <select value={selected?.key ?? ''} onChange={(e) => setSelection(e.target.value)}>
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
    </>
  );
}
