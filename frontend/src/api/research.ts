import { queryOptions, type QueryClient } from '@tanstack/react-query';

import { api } from '@/api/client';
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
  syncRuns: ['sync-runs'] as const,
  syncRunsFor: (symbol: string) => ['sync-runs', symbol] as const,
};

export const researchQueries = {
  targets: queryOptions({
    queryKey: researchKeys.targets,
    queryFn: ({ signal }) => api<ResearchTarget[]>('/research-targets', { signal }),
  }),
  materials: queryOptions({
    queryKey: researchKeys.materials,
    queryFn: ({ signal }) => api<MaterialInventory>('/workflow/materials', { signal }),
  }),
  snapshot: (symbol: string) =>
    queryOptions({
      queryKey: researchKeys.snapshot(symbol),
      queryFn: ({ signal }) =>
        api<ResearchSnapshot>(`/market/${encodeURIComponent(symbol)}/research`, { signal }),
      enabled: /^\d{6}$/.test(symbol),
    }),
  syncRuns: (symbol: string) =>
    queryOptions({
      queryKey: researchKeys.syncRunsFor(symbol),
      queryFn: ({ signal }) =>
        api<SyncRun[]>(`/sync-runs?symbol=${encodeURIComponent(symbol)}`, { signal }),
    }),
};

export const addResearchTarget = (input: ResearchTargetInput) =>
  api<ResearchTargetResult>('/research-targets', { method: 'POST', body: JSON.stringify(input) });
export const removeResearchTarget = (symbol: string) =>
  api<ResearchTargetRemoval>(`/research-targets/${encodeURIComponent(symbol)}`, {
    method: 'DELETE',
  });
export const prepareMaterials = (symbol: string) =>
  api<MaterialUpdateResult>('/workflow/materials/prepare', {
    method: 'POST',
    body: JSON.stringify({ symbol }),
  });
export const generateForecast = (symbol: string, revision: string) =>
  api<TrendForecast>(
    `/market/${encodeURIComponent(symbol)}/forecast?expected_revision=${encodeURIComponent(revision)}`,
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
