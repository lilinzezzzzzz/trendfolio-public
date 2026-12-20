import { Tag } from '@douyinfe/semi-ui';
import { Section } from '@/components/content-section';
import { DataTable, type Column } from '@/components/data-table';

import { toneToTagColor } from './format';
import type { LeverageItem, VolumePriceReportData } from '../../../contracts/volume-price/schema';

interface LeverageRow {
  name: string;
  item: LeverageItem;
}

const leverageColumns: Column<LeverageRow>[] = [
  {
    title: '项目',
    rowHeader: true,
    cell: (row) => <span className="cell-nowrap">{row.name}</span>,
  },
  {
    title: '状态 / 方向',
    cell: ({ item }) => {
      const label = item.judgment || '待核实';
      const color = item.judgment ? toneToTagColor(item.tone) : 'amber';
      return (
        <Tag size="small" color={color} type="light">
          {label}
        </Tag>
      );
    },
  },
  {
    title: '客观明细',
    cell: ({ item }) => <span className="break-text">{item.evidence || '待核实'}</span>,
  },
];

export function LeverageTable({
  session,
  leverage,
}: Pick<VolumePriceReportData, 'session' | 'leverage'>) {
  if (session !== 'close' && !leverage) return null;
  const leverageRows: LeverageRow[] = ['融资', '融券'].map((name) => ({
    name,
    item: leverage?.[name] ?? {},
  }));
  return (
    <Section surface="card" title="融资融券（日终披露）">
      <DataTable
        rows={leverageRows}
        columns={leverageColumns}
        rowKey="name"
        label="融资融券"
        pageSize={10}
        minWidth={560}
        showFooter={false}
      />
    </Section>
  );
}
