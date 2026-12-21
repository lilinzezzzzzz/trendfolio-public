import { useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useCallback, useSyncExternalStore } from 'react';

import { agentConnection } from '@/api/agent/connection';

// 旧连接数据仍可标识当前页面，但失效或重新核验失败后不能再授权请求。
// 普通后台刷新不改变权限。事件处理函数在发送时也读取同一份缓存状态。
export function taskAccess(cache: QueryClient, scope: string | null) {
  const state = cache.getQueryState(agentConnection.queryKey);
  if (
    state?.status !== 'success' ||
    state.isInvalidated ||
    !state.data ||
    (state.data.task_scope_id ?? null) !== scope
  )
    return 'blocked';
  return state.data.task_submission_enabled ? 'tasks' : 'legacy';
}

export function useTaskAccess(scope: string | null) {
  const cache = useQueryClient();
  const subscribe = useCallback(
    (notify: () => void) => cache.getQueryCache().subscribe(notify),
    [cache],
  );
  const currentAccess = useCallback(() => taskAccess(cache, scope), [cache, scope]);
  const access = useSyncExternalStore(subscribe, currentAccess);
  // 页面挂载时可能只有上次失败的连接缓存。只补做尚未发出的恢复请求，
  // 避免同范围重新核验成功后反复回查已拒绝的请求。
  const whenVerified = useCallback(
    (start: () => void) => {
      if (currentAccess() !== 'blocked') {
        start();
        return;
      }
      const unsubscribe = subscribe(() => {
        if (currentAccess() === 'blocked') return;
        unsubscribe();
        start();
      });
      return unsubscribe;
    },
    [currentAccess, subscribe],
  );
  return { verified: access !== 'blocked', currentAccess, whenVerified };
}
