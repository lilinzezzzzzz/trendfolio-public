import { queryOptions } from '@tanstack/react-query';

import { requestAgentTask, type AgentTask } from '@/api/agent/tasks';
import { requestJSON } from '@/api/client';
import type { components } from '@/types/api.generated';

export type TargetResearchEvidence = components['schemas']['TargetResearchEvidence'];
export type TargetResearchSubmission = components['schemas']['TargetResearchSubmission'];
type TargetResearchResult = components['schemas']['TargetResearchResult'];
type TargetResearchArchiveReceipt = components['schemas']['TargetResearchArchiveReceipt'];

const targetResearchPath = (symbol: string) =>
  `/api/v1/market/${encodeURIComponent(symbol)}/agent-research` as const;
const targetResearchTaskPath = (symbol: string, taskId: string) =>
  `${targetResearchPath(symbol)}/tasks/${encodeURIComponent(taskId)}` as const;

export const prepareTargetResearch = (symbol: string) =>
  requestJSON<TargetResearchEvidence>(`${targetResearchPath(symbol)}/prepare`, { method: 'POST' });

export const submitTargetResearch = (
  symbol: string,
  input: TargetResearchSubmission,
  signal: AbortSignal,
) =>
  requestAgentTask(`${targetResearchPath(symbol)}/tasks`, input, {
    method: 'POST',
    body: input,
    signal,
  });

export const targetResearchResultQuery = (
  symbol: string,
  task: Pick<AgentTask, 'task_scope_id' | 'task_id'>,
) =>
  queryOptions({
    queryKey: ['target-research-result', symbol, task.task_scope_id, task.task_id] as const,
    queryFn: ({ signal }) =>
      requestJSON<TargetResearchResult>(`${targetResearchTaskPath(symbol, task.task_id)}/result`, {
        signal,
      }),
  });

export const archiveTargetResearch = (symbol: string, taskId: string, repairExport = false) =>
  requestJSON<TargetResearchArchiveReceipt>(
    `${targetResearchTaskPath(symbol, taskId)}/archive${repairExport ? '?repair_export=true' : ''}`,
    { method: 'POST' },
  );
