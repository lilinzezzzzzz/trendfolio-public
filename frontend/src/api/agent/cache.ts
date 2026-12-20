import type { QueryClient } from '@tanstack/react-query';

import { refreshQueries } from '@/lib/query-refresh';

const conversationPrefix = (id: string | undefined) => ['agent-conversation', id] as const;

export const agentKeys = {
  connection: ['agent-connection'] as const,
  conversations: ['agent-conversations'] as const,
  conversationPrefix,
  conversation: (id: string | undefined, scope: string | null) =>
    [...conversationPrefix(id), scope] as const,
};

// 详情按范围隔离读取。更新同一原生会话后，各范围的旧副本都需重新核实。
export function invalidateAgentConversations(cache: QueryClient, id?: string | null) {
  const reads = [refreshQueries(cache, agentKeys.conversations)];
  if (id) reads.push(refreshQueries(cache, agentKeys.conversationPrefix(id)));
  return Promise.all(reads);
}
