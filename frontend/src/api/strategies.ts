import { queryOptions, skipToken } from '@tanstack/react-query';

import { requestJSON } from '@/api/client';
import type { StrategyDetail, StrategySummary } from '@/api/types';
import type { components } from '@/types/api.generated';

type Schemas = components['schemas'];
type StrategyDocument = Omit<Schemas['StrategyCreate'], 'request_id'>;
type SavedStrategy = Pick<StrategyDetail, 'id' | 'generation'>;

const strategiesPath = '/api/v1/strategies';
const strategyPath = (id: string) => `${strategiesPath}/${encodeURIComponent(id)}` as const;

export const strategyKeys = {
  list: ['strategies'] as const,
  detail: (id: string) => ['strategy', id] as const,
  revision: (id: string | undefined, revision: number | null) =>
    ['strategy-revision', id, revision] as const,
};

export const getStrategy = (id: string, signal?: AbortSignal) =>
  requestJSON<StrategyDetail>(strategyPath(id), { signal });

export const strategyQueries = {
  list: queryOptions({
    queryKey: strategyKeys.list,
    queryFn: ({ signal }) => requestJSON<StrategySummary[]>(strategiesPath, { signal }),
  }),
  detail: (id: string) =>
    queryOptions({
      queryKey: strategyKeys.detail(id),
      queryFn: ({ signal }) => getStrategy(id, signal),
      enabled: !!id,
    }),
  revision: (id: string | undefined, revision: number | null) =>
    queryOptions({
      queryKey: strategyKeys.revision(id, revision),
      queryFn:
        id && revision !== null
          ? ({ signal }) =>
              requestJSON<StrategyDetail>(`${strategyPath(id)}?revision=${revision}`, { signal })
          : skipToken,
    }),
};

export function createStrategy(document: StrategyDocument, requestId: string) {
  const body: Schemas['StrategyCreate'] = { ...document, request_id: requestId };
  return requestJSON<StrategyDetail>(strategiesPath, { method: 'POST', body });
}

export function updateStrategy(saved: SavedStrategy, document: StrategyDocument) {
  const body: Schemas['StrategyUpdate'] = { ...document, expected_generation: saved.generation };
  return requestJSON<StrategyDetail>(strategyPath(saved.id), { method: 'PUT', body });
}

export function setStrategyArchived(saved: SavedStrategy, archived: boolean) {
  const body: Schemas['ArchiveState'] = { expected_generation: saved.generation, archived };
  return requestJSON<StrategyDetail>(`${strategyPath(saved.id)}/archive-state`, {
    method: 'PUT',
    body,
  });
}

export function resetStrategy(saved: SavedStrategy) {
  const body: Schemas['StrategyReset'] = { expected_generation: saved.generation };
  return requestJSON<StrategyDetail>(`${strategyPath(saved.id)}/reset`, { method: 'POST', body });
}
