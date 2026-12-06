import { Tag } from '@douyinfe/semi-ui';
import { useQuery } from '@tanstack/react-query';

import { researchQueries } from '@/api/research';
import { Section } from '@/components/content-section';
import { DataTable } from '@/components/data-table';
import { Failure } from '@/components/query-state';
import { marketTimestamp } from '@/lib/format';

export function SyncRunHistory({ symbol }: { symbol: string }) {
  const runs = useQuery(researchQueries.syncRuns(symbol));
  return (
    <Section title="最近采集记录" aria-label="最近采集记录" className="section-divider">
      {runs.error ? (
        <Failure
          error={runs.error}
          onRetry={() => void runs.refetch()}
          retrying={runs.isFetching}
          retryLabel="重试读取采集记录"
        />
      ) : (
        <DataTable
          label="采集记录表"
          rows={runs.data ?? []}
          rowKey="id"
          loading={runs.isPending}
          pageSize={5}
          empty="该 ETF 暂无采集记录"
          columns={[
            { title: '采集时间（北京时间）', cell: (row) => marketTimestamp(row.created_at) },
            { title: '代码', accessor: 'symbol' },
            {
              title: '结果',
              cell: (row) => (
                <Tag color={row.status === 'success' ? 'green' : 'red'}>
                  {row.status === 'success'
                    ? '成功'
                    : row.status === 'failed'
                      ? '失败'
                      : row.status}
                </Tag>
              ),
            },
            {
              title: '详情',
              cell: (row) => <span className="small-text break-text">{row.detail}</span>,
            },
          ]}
        />
      )}
    </Section>
  );
}
