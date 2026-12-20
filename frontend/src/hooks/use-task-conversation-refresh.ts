import { useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';

import { invalidateAgentConversations } from '@/api/agent/cache';
import { taskIsActive, type AgentTask } from '@/api/agent/tasks';

// 由产生会话的业务显式接入。恢复终态也要刷新缓存，不重复提交任何命令。
export function useTaskConversationRefresh(task: AgentTask | null) {
  const cache = useQueryClient();
  useEffect(() => {
    if (task && !taskIsActive(task)) void invalidateAgentConversations(cache, task.conversation_id);
  }, [cache, task]);
}
