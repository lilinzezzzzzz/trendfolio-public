import { queryOptions, type QueryClient } from '@tanstack/react-query';

import { requestJSON } from '@/api/client';
import { requestAgentTask } from '@/api/agent/tasks';
import type {
  MaterialInventory,
  MaterialUpdateResult,
  ResearchSnapshot,
  ResearchTarget,
  ResearchTargetInput,
  ResearchTargetRemoval,
  ResearchTargetResult,
  SyncRun,
  TrendForecast,
} from '@/api/types';
import type { components } from '@/types/api.generated';

export type TargetResearchEvidence = components['schemas']['TargetResearchEvidence'];
export type TargetResearchSubmission = components['schemas']['TargetResearchSubmission'];
export type TargetResearchResult = components['schemas']['TargetResearchResult'];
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

export const readTargetResearch = (symbol: string, taskId: string, signal: AbortSignal) =>
  requestJSON<TargetResearchResult>(`${targetResearchTaskPath(symbol, taskId)}/result`, { signal });

export const archiveTargetResearch = (symbol: string, taskId: string, repairExport = false) =>
  requestJSON<TargetResearchArchiveReceipt>(
    `${targetResearchTaskPath(symbol, taskId)}/archive${repairExport ? '?repair_export=true' : ''}`,
    { method: 'POST' },
  );

export const researchKeys = {
  targets: ['research-targets'] as const,
  materials: ['market-materials'] as const,
  snapshots: ['market-research'] as const,
  snapshot: (symbol: string) => ['market-research', symbol] as const,
  syncRuns: ['sync-runs'] as const,
  syncRunsFor: (symbol: string) => ['sync-runs', symbol] as const,
};

export const researchQueries = {
  targets: queryOptions({
    queryKey: researchKeys.targets,
    queryFn: ({ signal }) => requestJSON<ResearchTarget[]>('/api/v1/research-targets', { signal }),
  }),
  materials: queryOptions({
    queryKey: researchKeys.materials,
    queryFn: ({ signal }) =>
      requestJSON<MaterialInventory>('/api/v1/workflow/materials', { signal }),
  }),
  snapshot: (symbol: string) =>
    queryOptions({
      queryKey: researchKeys.snapshot(symbol),
      queryFn: ({ signal }) =>
        requestJSON<ResearchSnapshot>(`/api/v1/market/${encodeURIComponent(symbol)}/research`, {
          signal,
        }),
      enabled: /^\d{6}$/.test(symbol),
    }),
  syncRuns: (symbol: string) =>
    queryOptions({
      queryKey: researchKeys.syncRunsFor(symbol),
      queryFn: ({ signal }) =>
        requestJSON<SyncRun[]>(`/api/v1/sync-runs?symbol=${encodeURIComponent(symbol)}`, {
          signal,
        }),
    }),
};

export const addResearchTarget = (input: ResearchTargetInput) =>
  requestJSON<ResearchTargetResult>('/api/v1/research-targets', { method: 'POST', body: input });
export const removeResearchTarget = (symbol: string) =>
  requestJSON<ResearchTargetRemoval>(`/api/v1/research-targets/${encodeURIComponent(symbol)}`, {
    method: 'DELETE',
  });
export const prepareMaterials = (symbol: string) =>
  requestJSON<MaterialUpdateResult>('/api/v1/workflow/materials/prepare', {
    method: 'POST',
    body: { symbol },
  });
export const generateForecast = (symbol: string, revision: string) =>
  requestJSON<TrendForecast>(
    `/api/v1/market/${encodeURIComponent(symbol)}/forecast?expected_revision=${encodeURIComponent(revision)}`,
    { cache: 'no-store' },
  );

export async function invalidateResearchData(cache: QueryClient) {
  await Promise.all(
    [
      researchKeys.targets,
      researchKeys.materials,
      researchKeys.snapshots,
      researchKeys.syncRuns,
    ].map((queryKey) => cache.invalidateQueries({ queryKey })),
  );
}
