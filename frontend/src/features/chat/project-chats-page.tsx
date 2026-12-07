import { Button } from '@douyinfe/semi-ui';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';

import { agentConnection, agentConversationsKey, listAgentConversations } from '@/api/agent';
import { AddButton } from '@/components/add-button';
import { CodexAppLink } from '@/components/codex-app-link';
import { DataTable } from '@/components/data-table';
import { ListPage } from '@/components/list-page';
import { EmptyState, Failure, Loading } from '@/components/query-state';
import { marketTimestamp } from '@/lib/format';

const newConversationAction = <AddButton label="新建对话" to="/chat/conversations" />;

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
    <ListPage title="Codex 对话" actionsLabel="会话列表操作" actions={newConversationAction}>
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
    </ListPage>
  );
}

export default function ProjectChatsPage() {
  const connection = useQuery(agentConnection);
  const selected = connection.data?.harness ? connection.data : null;
  if (connection.isSuccess && selected) {
    return <ProjectChats directory={selected.project_directory} />;
  }
  return (
    <ListPage
      title="Codex 对话"
      actionsLabel="会话列表操作"
      actions={selected && newConversationAction}
    >
      {connection.isPending ? (
        <Loading />
      ) : connection.isError ? (
        <Failure error={connection.error} onRetry={() => void connection.refetch()} />
      ) : (
        <EmptyState>
          <Link to="/settings">在本地设置选择 Codex</Link>
        </EmptyState>
      )}
    </ListPage>
  );
}
