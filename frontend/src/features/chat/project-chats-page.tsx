import { Button } from '@douyinfe/semi-ui';
import { useInfiniteQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';

import { agentKeys } from '@/api/agent/cache';
import { listAgentConversations } from '@/api/agent/conversations';
import { ApiError } from '@/api/client';
import { AddButton } from '@/components/add-button';
import { CodexAppLink } from '@/components/codex-app-link';
import { DataTable } from '@/components/data-table';
import { codexNavigationItem } from '@/components/layout/navigation';
import { ListPage } from '@/components/list-page';
import { EmptyState, Failure } from '@/components/query-state';
import { marketTimestamp } from '@/lib/format';

const newConversationAction = <AddButton label="新建对话" to="/chat/conversations" />;

export default function ProjectChatsPage() {
  const query = useInfiniteQuery({
    queryKey: agentKeys.conversations,
    queryFn: ({ pageParam, signal }) => listAgentConversations(pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    retry: false,
  });
  const errorCode = query.error instanceof ApiError ? query.error.code : undefined;
  if (errorCode === 'AGENT_NOT_CONFIGURED') {
    return (
      <ListPage title={codexNavigationItem.label}>
        <EmptyState>
          <Link to="/settings">在本地设置选择 Codex</Link>
        </EmptyState>
      </ListPage>
    );
  }

  const rows = query.data?.pages.flatMap((page) => page.conversations) ?? [];
  const canCreate = query.data !== undefined || errorCode === 'AGENT_UNAVAILABLE';
  return (
    <ListPage
      title={codexNavigationItem.label}
      actionsLabel="会话列表操作"
      actions={canCreate ? newConversationAction : undefined}
    >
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
              {
                title: '更新时间',
                cell: (row) => (
                  <span className="cell-nowrap">{marketTimestamp(row.updated_at)}</span>
                ),
              },
              {
                title: '操作',
                cell: (row) => (
                  <CodexAppLink
                    conversationId={row.id}
                    label={`在 Codex App 中打开 ${row.title}`}
                  />
                ),
              },
            ]}
          />
        )}
        {query.hasNextPage && (
          <div className="feedback-actions">
            <Button disabled={query.isFetching} onClick={() => void query.fetchNextPage()}>
              加载更多会话
            </Button>
          </div>
        )}
      </section>
    </ListPage>
  );
}
