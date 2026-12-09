import { Tag } from '@douyinfe/semi-ui';
import type { MaterialInventory, MaterialStatus } from '@/api/types';
import { Section } from '@/components/content-section';
import { DataTable } from '@/components/data-table';
import { Feedback } from '@/components/feedback-message';
import { MaterialState } from '@/features/data-center/components/material-state';
import { marketTimestamp } from '@/lib/format';

export function TargetMaterials({
  material,
  inventory,
}: {
  material: MaterialStatus | undefined;
  inventory: MaterialInventory;
}) {
  type Series = MaterialStatus['raw'] & { adjustment: string };
  const series: Series[] = material
    ? [
        { adjustment: '未复权', ...material.raw },
        { adjustment: '前复权', ...material.qfq },
      ]
    : [];
  return (
    <>
      <div className="material-grid">
        <Section title="数据质量" surface="card">
          <MaterialState material={material} />
          {material?.reasons.length ? (
            <ul className="bullet-list secondary-text">
              {material.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          ) : (
            <p className="secondary-text">
              {material
                ? '本地资料通过当前检查，可用于后续分析。'
                : '当前标的资料尚未返回，请更新后重试。'}
            </p>
          )}
          <p className="meta">检查时间：{marketTimestamp(inventory.checked_at)}</p>
          {material && (
            <details className="meta">
              <summary>行情修订版本</summary>
              <p className="break-text">{material.revision}</p>
            </details>
          )}
        </Section>
        <Section title="交易日历" surface="card">
          <Tag color={inventory.calendar_warning ? 'orange' : 'green'}>
            {inventory.calendar_warning ? '日历待核实' : '日历可用'}
          </Tag>
          <p>
            最近应完成交易日：
            <strong>{inventory.expected_session ?? '无法确认'}</strong>
          </p>
          <p className="meta break-text">来源：{inventory.calendar_source ?? '未提供'}</p>
          {inventory.calendar_warning && (
            <Feedback tone="warning" title={inventory.calendar_warning} />
          )}
        </Section>
      </div>
      <Section title="本地行情" surface="card">
        <DataTable
          label="本地行情与来源"
          rows={series}
          rowKey="adjustment"
          pageSize={10}
          empty="当前标的资料尚未返回，请更新后重试"
          columns={[
            { title: '价格口径', accessor: 'adjustment', rowHeader: true },
            {
              title: '行情覆盖日期',
              cell: (row) => (
                <span className="cell-nowrap">
                  {row.first_date ?? '—'} 至 {row.last_date ?? '—'}
                  <small className="cell-note">{row.rows} 个交易日</small>
                </span>
              ),
            },
            {
              title: '行情来源',
              cell: (row) => <span className="break-text">{row.source ?? '未提供'}</span>,
            },
            {
              title: '采集时间（北京时间）',
              cell: (row) => <span className="cell-nowrap">{marketTimestamp(row.fetched_at)}</span>,
            },
          ]}
        />
        <p className="meta">
          前复权价格用于趋势研究，未复权保留原始价格口径；来源、日期和采集批次分别保留。
        </p>
      </Section>
    </>
  );
}
