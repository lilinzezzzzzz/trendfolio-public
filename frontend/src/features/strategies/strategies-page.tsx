import { Tag } from '@douyinfe/semi-ui';
import { useQuery } from '@tanstack/react-query';
import { Link, useLocation, useSearchParams } from 'react-router-dom';

import { strategyQueries } from '@/api/strategies';
import { AddButton } from '@/components/add-button';
import { DataTable } from '@/components/data-table';
import { ListPage } from '@/components/list-page';
import { Failure } from '@/components/query-state';

export default function StrategiesPage() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const query = useQuery(strategyQueries.list);
  return (
    <ListPage
      title="策略中心"
      actions={
        <AddButton label="新建策略" to="/strategy/new" state={{ listSearch: location.search }} />
      }
    >
      {query.error ? (
        <Failure
          error={query.error}
          onRetry={() => void query.refetch()}
          retrying={query.isFetching}
          retryLabel="重试读取策略"
        />
      ) : (
        <DataTable
          label="策略列表"
          rowKey="id"
          rows={query.data ?? []}
          empty="暂无可用策略"
          loading={query.isPending}
          page={Number(params.get('page') ?? 1)}
          onPageChange={(page) => setParams(page > 1 ? { page: String(page) } : {})}
          columns={[
            {
              title: '名称',
              rowHeader: true,
              cell: (row) => (
                <Link
                  to={`/strategy/${encodeURIComponent(row.id)}`}
                  state={{ listSearch: location.search }}
                  className="table-link"
                >
                  {row.name}
                </Link>
              ),
            },
            { title: '描述', accessor: 'description' },
            { title: '版本', cell: (row) => <span className="cell-nowrap">v{row.revision}</span> },
            {
              title: '使用状态',
              cell: (row) => (
                <Tag color={row.archived ? 'grey' : 'green'}>
                  {row.archived ? '已归档' : row.built_in ? '内置默认' : '可选用'}
                </Tag>
              ),
            },
          ]}
        />
      )}
    </ListPage>
  );
}
