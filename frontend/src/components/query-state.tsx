import styles from './query-state.module.css';
import type { ReactNode } from 'react';
import { Button, Empty, Spin } from '@douyinfe/semi-ui';
import { IconFolderOpen } from '@douyinfe/semi-icons';

import { Feedback } from '@/components/feedback-message';

export function Loading() {
  return (
    <div className={styles.loading} role="status">
      <Spin />
      正在读取本地数据
    </div>
  );
}

export function Failure({
  error,
  onRetry,
  retryLabel = '重试',
  retrying = false,
}: {
  error: Error | null;
  onRetry?: () => void;
  retryLabel?: string;
  retrying?: boolean;
}) {
  return (
    <Feedback tone="error" title="数据读取失败">
      {error?.message ?? '请检查后端连接'}
      {onRetry && (
        <div className="feedback-actions">
          <Button theme="outline" disabled={retrying} onClick={onRetry}>
            {retryLabel}
          </Button>
        </div>
      )}
    </Feedback>
  );
}

export function EmptyState({ children }: { children: ReactNode }) {
  return (
    <Empty
      image={<IconFolderOpen size="extra-large" aria-hidden />}
      description={children}
      className={styles.empty}
    />
  );
}
