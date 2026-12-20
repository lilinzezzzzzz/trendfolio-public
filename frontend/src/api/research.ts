import { queryOptions } from '@tanstack/react-query';

import { requestJSON } from '@/api/client';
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

export const researchKeys = {
  targets: ['research-targets'] as const,
  materials: ['market-materials'] as const,
  snapshots: ['market-research'] as const,
  snapshot: (symbol: string) => ['market-research', symbol] as const,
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
