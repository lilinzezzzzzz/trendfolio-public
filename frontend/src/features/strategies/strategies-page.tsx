import { Tag } from '@douyinfe/semi-ui';
import { useQuery } from '@tanstack/react-query';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { IconPlus } from '@douyinfe/semi-icons';

import { strategyQueries } from '@/api/strategies';
import { DataTable } from '@/components/data-table';
import { IconActionTooltip } from '@/components/icon-action-tooltip';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { Failure } from '@/components/query-state';

export default function StrategiesPage() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const query = useQuery(strategyQueries.list);
  return (
    <div className="page-stack">
      <header className="page-toolbar">
        <h1 className="sr-only">策略中心</h1>
        <Breadcrumbs current="策略中心" />
        <IconActionTooltip label="新建策略">
          <Link
            to="/strategy/new"
            state={{ listSearch: location.search }}
            className="action-link primary-action icon-action-link"
          >
            <IconPlus aria-hidden />
          </Link>
        </IconActionTooltip>
      </header>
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
            { title: '版本', cell: (row) => `v${row.revision}` },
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
    </div>
  );
}
