import { queryOptions } from '@tanstack/react-query';

import { api } from '@/api/client';
import type { StrategyDetail, StrategySummary } from '@/api/types';

export const strategyKeys = {
  list: ['strategies'] as const,
  detail: (id: string) => ['strategy', id] as const,
};

export const getStrategy = (id: string, signal?: AbortSignal) =>
  api<StrategyDetail>(`/strategies/${encodeURIComponent(id)}`, { signal });

export const strategyQueries = {
  list: queryOptions({
    queryKey: strategyKeys.list,
    queryFn: ({ signal }) => api<StrategySummary[]>('/strategies', { signal }),
  }),
  detail: (id: string) =>
    queryOptions({
      queryKey: strategyKeys.detail(id),
      queryFn: ({ signal }) => getStrategy(id, signal),
      enabled: !!id,
    }),
};
