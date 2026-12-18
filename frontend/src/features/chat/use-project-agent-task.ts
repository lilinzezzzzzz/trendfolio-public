import { useCallback, useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';

import { findActiveConversationTask, readAgentTask, submitAgentTask } from '@/api/agent';
import { useAgentTask } from '@/features/agent-tasks/use-agent-task';

export function useProjectAgentTask(conversationId: string | undefined, scope: string | null) {
  const [search, setSearch] = useSearchParams();
  const routeTaskId = search.get('task');
  const restoreTask = useCallback(
    async (taskScope: string, signal: AbortSignal) => {
      if (routeTaskId)
        return readAgentTask(
          { task_id: routeTaskId, task_scope_id: taskScope, conversation_id: conversationId },
          signal,
        );
      if (conversationId) return findActiveConversationTask(conversationId, taskScope, signal);
    },
    [conversationId, routeTaskId],
  );
  const flow = useAgentTask({
    scope,
    conversationId,
    storageKey: `trendfolio.agent-task.${conversationId ?? 'new'}`,
    hasReference: !!routeTaskId,
    restoreTask,
  });
  const taskId = flow.task?.task_id;
  useEffect(() => {
    if (!conversationId && taskId && routeTaskId !== taskId)
      setSearch({ task: taskId }, { replace: true });
  }, [conversationId, routeTaskId, setSearch, taskId]);
  return {
    ...flow,
    clear: () => {
      if (flow.clear()) setSearch({}, { replace: true });
    },
    submit: (message: string, nativeId: string | undefined) =>
      flow.submit(
        (receipt, signal) =>
          submitAgentTask({ ...receipt, message, conversation_id: nativeId }, signal),
        nativeId,
      ),
  };
}
