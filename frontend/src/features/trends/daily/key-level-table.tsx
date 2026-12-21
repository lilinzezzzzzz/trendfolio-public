import type { KeyLevel } from '@/api/types';
import { DataTable, type Column } from '@/components/data-table';
import { formatSignedPercent } from '@/lib/format';
import { formatDailyPrice } from '../format';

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

export function KeyLevelTable({ levels, basis }: { levels: KeyLevel[]; basis: string }) {
  return (
    <div className="content-stack">
      <DataTable label="关键高低点表" rows={levels} rowKey="window" columns={levelColumns} />
      <p className="meta">
        {basis}
        。距离按最新已收盘价相对该位置计算；不代表已经确认的支撑、阻力或止损指令。
      </p>
    </div>
  );
}
