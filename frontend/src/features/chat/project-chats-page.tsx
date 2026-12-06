import { IconPlus } from '@douyinfe/semi-icons';
import { Button } from '@douyinfe/semi-ui';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';

import { agentConnection, agentConversationsKey, listAgentConversations } from '@/api/agent';
import { DataTable } from '@/components/data-table';
import { IconActionTooltip } from '@/components/icon-action-tooltip';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { EmptyState, Failure, Loading } from '@/components/query-state';
import { marketTimestamp } from '@/lib/format';

function ProjectChats({ directory }: { directory: string }) {
  const query = useInfiniteQuery({
    queryKey: [...agentConversationsKey, directory],
    queryFn: ({ pageParam, signal }) => listAgentConversations(pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    retry: false,
  });
  const rows = query.data?.pages.flatMap((page) => page.conversations) ?? [];
  return (
    <section className="content-stack" aria-label="Trendfolio 会话">
      {query.isError && (
        <Failure
          error={query.error}
          onRetry={() => void query.refetch()}
          retrying={query.isFetching}
        />
      )}
      {(!query.isError || rows.length > 0) && (
        <DataTable
          label="项目会话"
          rowKey="id"
          rows={rows}
          loading={query.isPending}
          empty="这个目录下暂无 Codex 会话"
          pageSize={20}
          columns={[
            {
              title: '会话',
              rowHeader: true,
              cell: (row) => (
                <Link className="table-link" to={`/chat/conversations/${row.id}`}>
                  {row.title}
                </Link>
              ),
            },
            { title: '更新时间', cell: (row) => marketTimestamp(row.updated_at) },
            {
              title: '操作',
              cell: (row) => (
                <a
                  aria-label={`在 Codex App 中打开 ${row.title}`}
                  href={`codex://threads/${row.id}`}
                >
                  在 App 中打开
                </a>
              ),
            },
          ]}
        />
      )}
      <div className="feedback-actions">
        {query.hasNextPage && (
          <Button disabled={query.isFetching} onClick={() => void query.fetchNextPage()}>
            加载更多会话
          </Button>
        )}
        {!query.isError && (
          <Button disabled={query.isFetching} onClick={() => void query.refetch()}>
            刷新会话
          </Button>
        )}
      </div>
    </section>
  );
}

export default function ProjectChatsPage() {
  const connection = useQuery(agentConnection);
  const selected = connection.data?.harness ? connection.data : null;
  return (
    <div className="page-stack">
      <header className="page-toolbar">
        <h1 className="sr-only">Codex 对话</h1>
        <Breadcrumbs current="Codex 对话" />
        {selected && (
          <IconActionTooltip label="新建对话">
            <Link className="action-link primary-action icon-action-link" to="/chat/conversations">
              <IconPlus aria-hidden />
            </Link>
          </IconActionTooltip>
        )}
      </header>
      {connection.isPending ? (
        <Loading />
      ) : connection.isError ? (
        <Failure error={connection.error} onRetry={() => void connection.refetch()} />
      ) : selected ? (
        <ProjectChats directory={selected.project_directory} />
      ) : (
        <EmptyState>
          <Link to="/settings">在本地设置选择 Codex</Link>
        </EmptyState>
      )}
    </div>
  );
}
