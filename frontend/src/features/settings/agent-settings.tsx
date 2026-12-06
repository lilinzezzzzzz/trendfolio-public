import { IconRefresh, IconTerminal } from '@douyinfe/semi-icons';
import { Button, Switch, Tag } from '@douyinfe/semi-ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  agentConnection,
  agentConversationsKey,
  listAgentConversations,
  openCodexProject,
  saveAgentSelection,
  type AgentConnection,
} from '@/api/agent';
import { Section } from '@/components/content-section';
import { Feedback } from '@/components/feedback-message';
import { Failure, Loading } from '@/components/query-state';
import styles from './agent-settings.module.css';

const checkStatuses = {
  idle: { color: 'grey', label: '待检查' },
  pending: { color: 'blue', label: '正在检查…' },
  success: { color: 'green', label: '可读取 Trendfolio 会话' },
  error: { color: 'red', label: '连接检查失败' },
} as const;

function CodexConnectionCard({ connection }: { connection: AgentConnection }) {
  const cache = useQueryClient();
  const check = useMutation({ mutationFn: () => listAgentConversations(null) });
  const save = useMutation({
    mutationFn: saveAgentSelection,
    onSuccess: (saved) => {
      cache.setQueryData(agentConnection.queryKey, saved);
      void cache.invalidateQueries({ queryKey: agentConversationsKey });
      check.reset();
      if (saved.harness === 'codex') check.mutate();
    },
  });
  const enabled = connection.harness === 'codex';
  const busy = save.isPending || check.isPending;
  const status = save.isPending
    ? { color: 'blue' as const, label: '正在保存…' }
    : enabled
      ? checkStatuses[check.status]
      : { color: 'grey' as const, label: '已停用' };

  return (
    <article className={`content-stack ${styles.provider}`} aria-labelledby="local-codex-title">
      <div className={styles.header}>
        <div className={styles.identity}>
          <span className={styles.icon} aria-hidden>
            <IconTerminal size="large" />
          </span>
          <div className={styles.summary}>
            <h3 id="local-codex-title">本机 Codex</h3>
            <div role="status">
              <Tag color={status.color}>{status.label}</Tag>
            </div>
          </div>
        </div>
        <Switch
          aria-label="启用本机 Codex"
          checked={enabled}
          disabled={busy}
          loading={save.isPending}
          onChange={(checked) => save.mutate(checked ? 'codex' : null)}
        />
      </div>
      <dl className={`field ${styles.project}`}>
        <dt>
          <strong>项目目录</strong>
        </dt>
        <dd>
          <code className={styles.path}>{connection.project_directory}</code>
        </dd>
        <dd className="meta">首次使用时，在 Codex App 的本地项目里添加此目录。</dd>
      </dl>
      {save.isError && <Feedback tone="error" title={save.error.message} />}
      {enabled && check.isError && <Feedback tone="error" title={check.error.message} />}
      {enabled && (
        <div className="inline-controls">
          <Button
            theme="outline"
            icon={<IconRefresh aria-hidden />}
            disabled={busy}
            onClick={() => check.mutate()}
          >
            检查连接
          </Button>
          <a className="action-link" href={openCodexProject(connection.project_directory)}>
            在 Codex App 中打开
          </a>
        </div>
      )}
    </article>
  );
}

export function AgentSettings() {
  const query = useQuery(agentConnection);
  return (
    <Section title="Agent Providers">
      {query.data ? (
        <CodexConnectionCard connection={query.data} />
      ) : query.isPending ? (
        <Loading />
      ) : (
        <Failure error={query.error} onRetry={() => void query.refetch()} />
      )}
    </Section>
  );
}
