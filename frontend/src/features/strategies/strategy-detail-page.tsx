import { Button, Input, Modal, Select, Tabs, TabPane, Tag, TextArea } from '@douyinfe/semi-ui';
import { useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { IconCopy, IconDownload } from '@douyinfe/semi-icons';

import { Feedback } from '@/components/feedback-message';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { api } from '@/api/client';
import { getStrategy, strategyKeys, strategyQueries } from '@/api/strategies';
import type { StrategyDetail } from '@/api/types';
import { Failure, Loading } from '@/components/query-state';
import styles from './strategy-detail-page.module.css';

function StrategyMarkdown({ content, title }: { content: string; title?: string }) {
  return (
    <article className={styles.markdown}>
      <Markdown
        skipHtml
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ node, children }) =>
            node?.position?.start.offset === 0 && children === title ? null : <h2>{children}</h2>,
          img: ({ alt }) => <span>{alt}</span>,
          table: ({ children }) => (
            <div className={styles.markdownTable} role="region" aria-label="策略表格" tabIndex={0}>
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {content}
      </Markdown>
    </article>
  );
}

function DocumentForm({
  initial,
  copy,
  listSearch,
}: {
  initial?: StrategyDetail;
  copy?: StrategyDetail;
  listSearch: string;
}) {
  const navigate = useNavigate();
  const cache = useQueryClient();
  const [saved, setSaved] = useState(initial);
  const [name, setName] = useState(initial?.name ?? (copy ? copy.name + ' 副本' : ''));
  const [description, setDescription] = useState((initial ?? copy)?.description ?? '');
  const [markdown, setMarkdown] = useState((initial ?? copy)?.markdown ?? '');
  const [requestId] = useState(() => crypto.randomUUID());
  const [history, setHistory] = useState<number | null>(null);
  const [resetOpen, setResetOpen] = useState(false);
  const historical = useQuery({
    queryKey: ['strategy-revision', saved?.id, history],
    queryFn: () => api<StrategyDetail>(`/strategies/${saved!.id}?revision=${history}`),
    enabled: !!saved && history !== null,
  });
  const readonly = saved?.archived || history !== null;
  const mutation = useMutation({
    mutationFn: async (action: 'save' | 'archive' | 'reload' | 'reset') => {
      if (action === 'reload' && saved) return getStrategy(saved.id);
      if (action === 'reset') {
        if (!saved?.built_in) throw new Error('只有内置策略可恢复默认');
        return api<StrategyDetail>(`/strategies/${saved.id}/reset`, {
          method: 'POST',
          body: JSON.stringify({ expected_generation: saved.generation }),
        });
      }
      if (action === 'archive' && saved)
        return api<StrategyDetail>(`/strategies/${saved.id}/archive-state`, {
          method: 'PUT',
          body: JSON.stringify({
            expected_generation: saved.generation,
            archived: !saved.archived,
          }),
        });
      const fields = {
        name,
        description,
        symbols: saved?.symbols ?? [],
        markdown,
      };
      return api<StrategyDetail>(saved ? `/strategies/${saved.id}` : '/strategies', {
        method: saved ? 'PUT' : 'POST',
        body: JSON.stringify(
          saved
            ? { ...fields, expected_generation: saved.generation }
            : { ...fields, request_id: requestId },
        ),
      });
    },
    onSuccess: async (row, action) => {
      setSaved(row);
      setName(row.name);
      setDescription(row.description);
      setMarkdown(row.markdown);
      cache.setQueryData(strategyKeys.detail(row.id), row);
      await cache.invalidateQueries({ queryKey: strategyKeys.list });
      if (action === 'reset') setResetOpen(false);
      if (!initial) {
        void navigate('/strategy/' + row.id, { replace: true, state: { listSearch } });
      }
    },
  });
  const view = history === null ? saved : historical.data;
  const dirty =
    !saved ||
    name !== saved.name ||
    description !== saved.description ||
    markdown !== saved.markdown;
  const content = history === null ? markdown : view?.markdown;
  const title = history !== null ? (view?.name ?? '历史版本') : (saved?.name ?? '新建策略');
  const draft = history === null && dirty;
  const version = history ?? saved?.revision;
  const download = content && (
    <a
      className="action-link"
      download={`${saved?.id ?? 'strategy'}-${history ?? (draft ? 'draft' : 'v' + version)}.md`}
      href={
        'data:text/markdown;charset=utf-8,' +
        encodeURIComponent((draft ? '> 未保存草稿\n\n' : '') + content)
      }
    >
      <IconDownload aria-hidden />
      导出 Markdown
    </a>
  );
  return (
    <div className="page-stack strategy-page">
      <header className="document-heading">
        <h1 className="sr-only">{title}</h1>
        <div className="document-title">
          <div className="inline-controls">
            <Breadcrumbs
              parents={[{ label: '策略中心', to: '/strategy' + listSearch }]}
              current={title}
            />
            {saved?.built_in && <Tag color="grey">内置默认</Tag>}
            {saved?.archived && <Tag color="grey">已归档</Tag>}
            {saved?.revision === 1 && <Tag>v{version}</Tag>}
          </div>
          {readonly && view && <p className="secondary-text break-text">{view.description}</p>}
          {saved?.built_in && (
            <p className="secondary-text">名称和描述为只读。程序计算继续使用引擎配置和算法版本。</p>
          )}
        </div>
        {(saved || download) && (
          <div className="inline-controls">
            {saved && saved.revision > 1 && (
              <>
                <span id="strategy-version-label" className="sr-only">
                  查看版本
                </span>
                <Select
                  aria-labelledby="strategy-version-label"
                  className="revision-select"
                  disabled={mutation.isPending}
                  value={history ?? 0}
                  optionList={[
                    { value: 0, label: `当前 v${saved.revision}`, showTick: false },
                    ...Array.from({ length: saved.revision - 1 }, (_, index) => {
                      const revision = saved.revision - index - 1;
                      return { value: revision, label: `v${revision}`, showTick: false };
                    }),
                  ]}
                  onChange={(value) =>
                    setHistory(typeof value === 'number' && value > 0 ? value : null)
                  }
                />
              </>
            )}
            {view && (
              <Link to="/strategy/new" state={{ copy: view, listSearch }} className="action-link">
                <IconCopy aria-hidden />
                复制为新策略
              </Link>
            )}
            {download}
            {saved?.archived && history === null && (
              <Button disabled={mutation.isPending} onClick={() => mutation.mutate('archive')}>
                恢复策略
              </Button>
            )}
          </div>
        )}
      </header>

      {mutation.isError && !resetOpen && (
        <Feedback title={mutation.error.message} tone="error">
          {saved && (
            <Button theme="outline" onClick={() => mutation.mutate('reload')}>
              舍弃草稿并重新载入
            </Button>
          )}
        </Feedback>
      )}

      {readonly ? (
        history !== null && historical.error ? (
          <Failure error={historical.error} onRetry={() => void historical.refetch()} />
        ) : content === undefined ? (
          <Loading />
        ) : (
          <section className="document-panel">
            <h2 className="panel-heading">策略正文</h2>
            <div className="panel-body">
              <StrategyMarkdown content={content} title={title} />
            </div>
          </section>
        )
      ) : (
        <form
          aria-label={title}
          className="document-panel"
          onSubmit={(event) => {
            event.preventDefault();
            if (dirty && markdown.trim() && !mutation.isPending) mutation.mutate('save');
          }}
        >
          <fieldset disabled={mutation.isPending}>
            <div className="content-stack panel-body">
              <div className="field">
                <label htmlFor="strategy-name">名称</label>
                {saved?.built_in ? (
                  <TextArea
                    id="strategy-name"
                    className={styles.readonlySingleLine}
                    rows={1}
                    readOnly
                    value={name}
                  />
                ) : (
                  <Input
                    id="strategy-name"
                    required
                    maxLength={100}
                    value={name}
                    onChange={setName}
                  />
                )}
              </div>
              <div className="field">
                <label htmlFor="strategy-description">描述</label>
                <TextArea
                  id="strategy-description"
                  rows={3}
                  resize="vertical"
                  readOnly={saved?.built_in}
                  required={!saved?.built_in}
                  maxLength={500}
                  value={description}
                  onChange={setDescription}
                />
              </div>
            </div>

            <Tabs
              defaultActiveKey="edit"
              keepDOM={false}
              preventScroll
              className="editor-tabs content-tabs"
            >
              <TabPane itemKey="edit" tab="编辑正文">
                <TextArea
                  aria-label="Markdown 正文"
                  className={styles.editorInput}
                  required
                  maxLength={65536}
                  value={markdown}
                  onChange={setMarkdown}
                />
              </TabPane>
              <TabPane itemKey="preview" tab="预览">
                <div className="editor-preview">
                  {markdown.trim() ? (
                    <StrategyMarkdown content={markdown} />
                  ) : (
                    <p className="secondary-text">输入 Markdown 后可预览正文。</p>
                  )}
                </div>
              </TabPane>
              <TabPane itemKey="split" tab="双栏对照">
                <div className={styles.splitGrid}>
                  <TextArea
                    aria-label="Markdown 正文（分栏）"
                    className={styles.editorInput}
                    required
                    maxLength={65536}
                    value={markdown}
                    onChange={setMarkdown}
                  />
                  <div className="editor-preview">
                    {markdown.trim() ? (
                      <StrategyMarkdown content={markdown} />
                    ) : (
                      <p className="secondary-text">输入 Markdown 后可实时预览正文。</p>
                    )}
                  </div>
                </div>
              </TabPane>
            </Tabs>
            <div className="panel-footer form-actions">
              {saved?.built_in && (
                <Button
                  htmlType="button"
                  theme="outline"
                  onClick={() => {
                    mutation.reset();
                    setResetOpen(true);
                  }}
                >
                  恢复默认
                </Button>
              )}
              {saved && !saved.built_in && (
                <Button
                  htmlType="button"
                  theme="outline"
                  disabled={dirty}
                  onClick={() => mutation.mutate('archive')}
                >
                  归档策略
                </Button>
              )}
              <Button htmlType="submit" theme="solid" disabled={!dirty || !markdown.trim()}>
                {mutation.isPending && mutation.variables === 'save' ? '正在保存…' : '保存策略'}
              </Button>
            </div>
          </fieldset>
        </form>
      )}
      {resetOpen && (
        <Modal
          title="恢复默认策略"
          visible
          centered
          width="min(440px, calc(100vw - 32px))"
          onCancel={() => {
            if (!mutation.isPending) setResetOpen(false);
          }}
          onOk={() => {
            if (!mutation.isPending) mutation.mutate('reset');
          }}
          okText="确认恢复默认"
          okType="danger"
          confirmLoading={mutation.isPending}
          okButtonProps={{ disabled: mutation.isPending }}
          cancelButtonProps={{ autoFocus: true, disabled: mutation.isPending }}
          closable={false}
          closeOnEsc={!mutation.isPending}
          maskClosable={false}
        >
          <div className="form-fields">
            <p>名称、描述和正文将恢复为第 1 版。已保存的历史修订会保留。</p>
            {dirty && <p>当前未保存的草稿将被舍弃。</p>}
            {mutation.error && <Failure error={mutation.error} />}
          </div>
        </Modal>
      )}
    </div>
  );
}

export default function StrategyDetailPage() {
  const { strategyId = '' } = useParams();
  const location = useLocation();
  const fresh = strategyId === 'new';
  const query = useQuery({
    ...strategyQueries.detail(strategyId),
    enabled: !fresh && !!strategyId,
  });
  const search = location.state?.listSearch;
  const listSearch = typeof search === 'string' && /^\?page=\d+$/.test(search) ? search : '';
  if (fresh) return <DocumentForm key="new" copy={location.state?.copy} listSearch={listSearch} />;
  if (query.data && !query.error) {
    return <DocumentForm key={strategyId} initial={query.data} listSearch={listSearch} />;
  }
  return (
    <div className="page-stack">
      <Breadcrumbs
        parents={[{ label: '策略中心', to: '/strategy' + listSearch }]}
        current="策略详情"
      />
      {query.error ? (
        <Failure error={query.error} onRetry={() => void query.refetch()} />
      ) : (
        <Loading />
      )}
    </div>
  );
}
