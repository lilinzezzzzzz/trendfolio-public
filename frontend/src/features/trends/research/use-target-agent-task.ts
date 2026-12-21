import { submitTargetResearch } from '@/api/target-research';
import { loadReceipt } from '@/features/agent-tasks/task-receipt';
import { useAgentTask } from '@/features/agent-tasks/use-agent-task';
import { useTaskConversationRefresh } from '@/hooks/use-task-conversation-refresh';

const targetReceiptKey = (symbol: string) => `trendfolio.agent-task.target.${symbol}`;

export function hasTargetResearchReceipt(symbol: string) {
  return loadReceipt(targetReceiptKey(symbol)) !== null;
}

export function useTargetAgentTask(
  symbol: string,
  scope: string | null,
  submissionEnabled: boolean,
) {
  const flow = useAgentTask({ scope, submissionEnabled, storageKey: targetReceiptKey(symbol) });
  // 准备阶段就失败或取消的研究可能没有绑定原生会话。
  useTaskConversationRefresh(flow.task?.conversation_id ? flow.task : null);
  return {
    ...flow,
    submit: (contextVersion: string) =>
      flow.submit((receipt, signal) =>
        submitTargetResearch(symbol, { ...receipt, context_version: contextVersion }, signal),
      ),
  };
}
