import { IconAlertCircle, IconRefresh } from '@douyinfe/semi-icons';
import { Tooltip } from '@douyinfe/semi-ui';
import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { getJSON } from '@/api/client';
import type { Health } from '@/api/types';

import styles from './connection-status.module.css';

export function ConnectionStatus() {
  const [hintVisible, setHintVisible] = useState(false);
  const query = useQuery({
    queryKey: ['health'],
    queryFn: ({ signal }) => getJSON<Health>('/api/health', signal),
  });

  useEffect(() => {
    if (!hintVisible) return;
    function dismissOnEscape(event: KeyboardEvent) {
      if (event.key === 'Escape' && !event.defaultPrevented) setHintVisible(false);
    }
    document.addEventListener('keydown', dismissOnEscape);
    return () => document.removeEventListener('keydown', dismissOnEscape);
  }, [hintVisible]);

  const state = query.isPending ? 'pending' : query.error ? 'error' : 'ready';
  const label = query.isPending ? '正在连接' : query.error ? '连接失败' : '服务已连接';
  const hint = query.isPending
    ? '正在连接服务'
    : query.error
      ? '连接失败 · 点击重试'
      : '服务已连接 · 点击重新检查';

  return (
    <div className="connection-status">
      <Tooltip
        content={hint}
        position="bottomRight"
        visible={hintVisible}
        onVisibleChange={setHintVisible}
        closeOnEsc
      >
        <button
          type="button"
          className={styles.indicator}
          data-state={state}
          aria-label={label}
          aria-busy={query.isFetching}
          onClick={() => {
            if (!query.isFetching) void query.refetch();
          }}
        >
          {query.isFetching ? (
            <IconRefresh className={`${styles.icon} is-spinning`} aria-hidden />
          ) : query.error ? (
            <IconAlertCircle className={styles.icon} aria-hidden />
          ) : (
            <span className={styles.dot} aria-hidden />
          )}
        </button>
      </Tooltip>
      <span className="sr-only" role="status">
        {label}
      </span>
    </div>
  );
}
