import { QueryClient } from '@tanstack/react-query';

import { retryQuery } from '@/api/client';
import { clientConfig } from '@/config';

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: clientConfig.query_stale_seconds * 1000,
      gcTime: clientConfig.query_cache_seconds * 1000,
      retry: retryQuery,
      retryDelay: clientConfig.query_retry_delay_seconds * 1000,
      refetchOnWindowFocus: clientConfig.refetch_on_window_focus,
      refetchOnMount: clientConfig.refetch_on_mount,
      refetchOnReconnect: clientConfig.refetch_on_reconnect,
    },
    // 写操作的自动重试须先建立对应的幂等契约。
    mutations: { retry: 0 },
  },
});
