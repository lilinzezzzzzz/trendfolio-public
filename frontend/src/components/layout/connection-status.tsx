import { useQuery } from '@tanstack/react-query';

import { api } from '@/api/client';
import type { Health } from '@/api/types';
import { RefreshButton } from '@/components/refresh-button';

import styles from './connection-status.module.css';

export function ConnectionStatus() {
  const query = useQuery({
    queryKey: ['health'],
    queryFn: ({ signal }) => api<Health>('/health', { signal }),
  });
  const state = query.isPending ? 'pending' : query.error ? 'error' : 'ready';
  const label = query.isPending ? '正在连接' : query.error ? '连接失败' : '服务已连接';
  const action = query.error ? '重试连接' : '刷新连接';
  return (
    <div className="connection-status">
      <span role="status" className={styles.pill} data-state={state}>
        <span className={styles.dot} aria-hidden />
        <span>{label}</span>
      </span>
      <RefreshButton label={action} busy={query.isFetching} onClick={() => void query.refetch()} />
    </div>
  );
}
