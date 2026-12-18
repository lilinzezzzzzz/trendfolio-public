import { queryOptions } from '@tanstack/react-query';

import { ApiError, requestJSON } from '@/api/client';
import type { Health } from '@/api/types';

const healthPath = '/api/health';

export const healthQueries = {
  status: queryOptions({
    queryKey: ['health'],
    queryFn: ({ signal }) => requestJSON<Health>(healthPath, { signal }),
  }),
  // 独立探测服务是否要求令牌，不能复用已认证的连接结果。
  tokenRequired: queryOptions({
    queryKey: ['session-token-required'],
    queryFn: async ({ signal }) => {
      try {
        await requestJSON<Health>(healthPath, { signal, useSessionToken: false });
        return false;
      } catch (problem) {
        if (problem instanceof ApiError && problem.code === 'UNAUTHORIZED') return true;
        throw problem;
      }
    },
    retry: false,
  }),
};
