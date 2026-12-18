import { useInfiniteQuery } from '@tanstack/react-query';
import { useMemo } from 'react';

import { agentKeys } from '@/api/agent/cache';
import { readAgentConversation } from '@/api/agent/conversations';
import type { AgentMessage } from '@/api/agent/stream';
import { indexHistory, mergeMessages } from './message-merge';

export function useConversationHistory(
  nativeId: string | undefined,
  scope: string | null,
  pending: boolean,
  liveMessages: AgentMessage[],
) {
  const history = useInfiniteQuery({
    queryKey: agentKeys.conversation(nativeId, scope),
    queryFn: ({ pageParam, signal }) => readAgentConversation(nativeId ?? '', pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    enabled: !!nativeId,
    refetchOnMount: 'always',
    refetchOnWindowFocus: pending ? false : 'always',
    retry: false,
  });
  const pages = history.data?.pages;
  // 流式增量频繁到达时，已加载的历史页只需建立一次索引。
  const saved = useMemo(() => indexHistory(pages), [pages]);
  const messages = useMemo(() => mergeMessages(saved, liveMessages), [saved, liveMessages]);
  return {
    history,
    messages,
    title: pages?.[0]?.conversation.title,
    lastTurn: pages?.[0]?.last_turn_status,
    visibleId: history.data ? nativeId : undefined,
  };
}
