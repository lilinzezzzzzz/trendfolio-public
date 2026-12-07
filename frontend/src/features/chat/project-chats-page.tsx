import { Button } from '@douyinfe/semi-ui';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';

import { agentConnection, agentConversationsKey, listAgentConversations } from '@/api/agent';
import { AddButton } from '@/components/add-button';
import { CodexAppLink } from '@/components/codex-app-link';
import { DataTable } from '@/components/data-table';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { EmptyState, Failure, Loading } from '@/components/query-state';
import { RefreshButton } from '@/components/refresh-button';
import { marketTimestamp } from '@/lib/format';

function ProjectChatsHeader({
  showActions,
  refresh,
}: {
  showActions: boolean;
  refresh?: ReactNode;
}) {
  return (
    <header className="page-toolbar">
      <h1 className="sr-only">Codex 对话</h1>
      <Breadcrumbs current="Codex 对话" />
      {showActions && (
        <div className="inline-controls" role="group" aria-label="会话列表操作">
          {refresh}
          <AddButton label="新建对话" to="/chat/conversations" />
        </div>
      )}
    </header>
  );
}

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
    <>
      <ProjectChatsHeader
        showActions
        refresh={
          !query.isError && (
            <RefreshButton
              label="刷新会话"
              busy={query.isFetching}
              disabled={query.isFetching}
              onClick={() => void query.refetch()}
            />
          )
        }
      />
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
    </>
  );
}

export default function ProjectChatsPage() {
  const connection = useQuery(agentConnection);
  const selected = connection.data?.harness ? connection.data : null;
  return (
    <div className="page-stack">
      {connection.isSuccess && selected ? (
        <ProjectChats directory={selected.project_directory} />
      ) : (
        <>
          <ProjectChatsHeader showActions={!!selected} />
          {connection.isPending ? (
            <Loading />
          ) : connection.isError ? (
            <Failure error={connection.error} onRetry={() => void connection.refetch()} />
          ) : (
            <EmptyState>
              <Link to="/settings">在本地设置选择 Codex</Link>
            </EmptyState>
          )}
        </>
      )}
    </div>
  );
}
