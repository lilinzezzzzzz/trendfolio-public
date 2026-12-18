import { submitTargetResearch } from '@/api/research';
import { loadReceipt } from '@/features/agent-tasks/task-receipt';
import { useAgentTask } from '@/features/agent-tasks/use-agent-task';

const targetReceiptKey = (symbol: string) => `trendfolio.agent-task.target.${symbol}`;

export function hasTargetResearchReceipt(symbol: string) {
  return loadReceipt(targetReceiptKey(symbol)) !== null;
}

export function useTargetAgentTask(symbol: string, scope: string | null) {
  const flow = useAgentTask({ scope, storageKey: targetReceiptKey(symbol) });
  return {
    ...flow,
    submit: (contextVersion: string) =>
      flow.submit((receipt, signal) =>
        submitTargetResearch(symbol, { ...receipt, context_version: contextVersion }, signal),
      ),
  };
}
