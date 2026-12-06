import { useQuery } from '@tanstack/react-query';
import { IconRefresh } from '@douyinfe/semi-icons';
import { Button, Tag } from '@douyinfe/semi-ui';

import { api } from '@/api/client';
import type { Health } from '@/api/types';

export function ConnectionStatus() {
  const query = useQuery({
    queryKey: ['health'],
    queryFn: ({ signal }) => api<Health>('/health', { signal }),
  });
  const action = query.error ? '重试连接' : '刷新连接';
  return (
    <div className="connection-status">
      <span role="status">
        <Tag color={query.isPending ? 'grey' : query.error ? 'orange' : 'green'} shape="circle">
          {query.isPending ? '正在连接' : query.error ? '连接失败' : '服务已连接'}
        </Tag>
      </span>
      <Button
        theme="borderless"
        type="tertiary"
        icon={<IconRefresh aria-hidden className={query.isFetching ? 'is-spinning' : undefined} />}
        aria-label={action}
        title={action}
        aria-busy={query.isFetching}
        onClick={() => void query.refetch()}
      />
    </div>
  );
}
