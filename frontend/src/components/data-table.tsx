import { useState, type ComponentProps, type ReactNode } from 'react';
import { Pagination, Table } from '@douyinfe/semi-ui';
import type { ColumnProps, TableComponents } from '@douyinfe/semi-ui/lib/es/table';

import { EmptyState, Loading } from '@/components/query-state';
import styles from './data-table.module.css';

export interface Column<Row> {
  title: string;
  accessor?: keyof Row;
  cell?: (row: Row) => ReactNode;
  rowHeader?: boolean;
  /** 仅用于宽度可控的首列，与行标题的语义独立。 */
  sticky?: boolean;
}

function NativeTable(props: ComponentProps<'table'>) {
  return <table {...props} role={undefined} aria-rowcount={undefined} aria-colcount={undefined} />;
}

function TableCell(props: ComponentProps<'td'>) {
  if (props.role === 'rowheader') return <th {...props} scope="row" />;
  return <td {...props} />;
}

// These tables display read-only records, with links and buttons inside individual cells.
const tableComponents: TableComponents = { body: { outer: NativeTable, cell: TableCell } };

export function DataTable<Row extends object>({
  rows,
  columns,
  rowKey,
  label,
  page,
  onPageChange,
  pageSize = 10,
  loading,
  empty = '暂无记录',
  minWidth,
  showFooter = true,
}: {
  rows: Row[];
  columns: Column<Row>[];
  rowKey: keyof Row;
  label: string;
  page?: number;
  onPageChange?: (page: number) => void;
  pageSize?: number;
  loading?: boolean;
  empty?: ReactNode;
  minWidth?: number;
  showFooter?: boolean;
}) {
  const [localPage, setLocalPage] = useState(1);
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const requestedPage = page ?? localPage;
  const current = Number.isInteger(requestedPage) ? Math.max(1, Math.min(requestedPage, pages)) : 1;
  const change = onPageChange ?? setLocalPage;
  const tableColumns: ColumnProps<Row>[] = columns.map(({ title, accessor, cell, rowHeader }) => ({
    key: title,
    title,
    onHeaderCell: () => ({ scope: 'col' }),
    onCell: () => ({ role: rowHeader ? 'rowheader' : 'cell' }),
    render: (_value, row) =>
      cell ? cell(row) : String(accessor === undefined ? '—' : (row[accessor] ?? '—')),
  }));

  if (loading) return <Loading />;

  return (
    <div className={styles.table}>
      <div
        className={styles.region}
        data-sticky-first={columns[0]?.sticky}
        role="region"
        aria-label={label}
        tabIndex={0}
      >
        <Table<Row>
          columns={tableColumns}
          components={tableComponents}
          dataSource={rows.slice((current - 1) * pageSize, current * pageSize)}
          rowKey={String(rowKey)}
          pagination={false}
          empty={<EmptyState>{empty}</EmptyState>}
          style={
            rows.length ? { minWidth: minWidth ?? Math.max(420, columns.length * 148) } : undefined
          }
        />
      </div>
      {(showFooter || pages > 1) && (
        <div className={styles.footer}>
          {showFooter ? <span>共 {rows.length} 条记录</span> : <span />}
          {pages > 1 && (
            <Pagination
              currentPage={current}
              total={rows.length}
              pageSize={pageSize}
              onPageChange={change}
              prevText="上一页"
              nextText="下一页"
            />
          )}
        </div>
      )}
    </div>
  );
}
