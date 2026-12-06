import { Button, Input } from '@douyinfe/semi-ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';

import { ApiError, api } from '@/api/client';
import { Section } from '@/components/content-section';
import { Feedback } from '@/components/feedback-message';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { AgentSettings } from '@/features/settings/agent-settings';
import { readSessionToken, saveSessionToken } from '@/lib/session-token';

function SessionConnection() {
  const cache = useQueryClient();
  const [token, setToken] = useState(readSessionToken);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const requirement = useQuery({
    queryKey: ['session-token-required'],
    queryFn: async ({ signal }) => {
      try {
        await api('/health', { signal, useSessionToken: false });
        return false;
      } catch (problem) {
        if (problem instanceof ApiError && problem.code === 'UNAUTHORIZED') return true;
        throw problem;
      }
    },
    retry: false,
  });

  if (requirement.data !== true) return null;
  return (
    <Section title="会话连接">
      {notice && <Feedback tone="success" title={notice} />}
      {error && <Feedback tone="error" title={error} />}
      <p className="secondary-text">此服务已启用 API 访问令牌。令牌仅保存在当前浏览器会话。</p>
      <form
        className="content-stack"
        onSubmit={async (event) => {
          event.preventDefault();
          setNotice('');
          setError('');
          try {
            setBusy(true);
            saveSessionToken(token);
            await cache.cancelQueries();
            await cache.resetQueries();
            setNotice('会话令牌已更新');
          } catch {
            setError('浏览器无法保存会话令牌，请检查存储权限后重试。');
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="field">
          <label htmlFor="local-api-token">会话访问令牌</label>
          <Input
            type="password"
            id="local-api-token"
            value={token}
            onChange={setToken}
            autoComplete="off"
          />
        </div>
        <Button htmlType="submit" theme="solid" disabled={busy}>
          应用
        </Button>
      </form>
    </Section>
  );
}

export default function SettingsPage() {
  return (
    <div className="page-stack settings-page">
      <h1 className="sr-only">本地设置</h1>
      <Breadcrumbs current="本地设置" />
      <AgentSettings />
      <SessionConnection />
      <Section title="本地配置" className="section-divider">
        <dl className="settings-list">
          <div className="settings-row">
            <dt className="secondary-text">服务连接</dt>
            <dd>页面与 API 使用同一个本地服务。</dd>
          </div>
          <div className="settings-row">
            <dt className="secondary-text">行情与研究参数</dt>
            <dd>由本地配置文件管理，页面不覆盖连接参数。</dd>
          </div>
        </dl>
      </Section>
    </div>
  );
}
