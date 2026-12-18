import { Button, Input, Modal, Select, Tag, TextArea } from '@douyinfe/semi-ui';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { IconCopy, IconDownload } from '@douyinfe/semi-icons';

import type { StrategyDetail } from '@/api/types';
import { Feedback } from '@/components/feedback-message';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { Failure, Loading } from '@/components/query-state';
import { StrategyMarkdown, MarkdownEditor } from './strategy-markdown';
import { useStrategyEditor } from './use-strategy-editor';
import styles from './strategy-detail-page.module.css';

export function StrategyDocumentForm({
  initial,
  copy,
  listSearch,
}: {
  initial?: StrategyDetail;
  copy?: StrategyDetail;
  listSearch: string;
}) {
  const navigate = useNavigate();
  const [resetOpen, setResetOpen] = useState(false);

  const {
    saved,
    fields: { name, description, markdown },
    edit,
    history,
    setHistory,
    historical,
    readonly,
    mutation,
    view,
    dirty,
    content,
  } = useStrategyEditor(initial, copy, (id) => {
    void navigate('/strategy/' + id, { replace: true, state: { listSearch } });
  });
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
    <div className={`page-stack ${styles.page}`}>
      <header className={styles.heading}>
        <h1 className="sr-only">{title}</h1>
        <div className={styles.title}>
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
                  className={styles.revisionSelect}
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
          <section className={styles.panel}>
            <h2 className={styles.panelHeading}>策略正文</h2>
            <div className={styles.panelBody}>
              <StrategyMarkdown content={content} title={title} />
            </div>
          </section>
        )
      ) : (
        <form
          aria-label={title}
          className={styles.panel}
          onSubmit={(event) => {
            event.preventDefault();
            if (dirty && markdown.trim() && !mutation.isPending) mutation.mutate('save');
          }}
        >
          <fieldset disabled={mutation.isPending}>
            <div className={`content-stack ${styles.panelBody}`}>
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
                    onChange={(name) => edit({ name })}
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
                  onChange={(description) => edit({ description })}
                />
              </div>
            </div>

            <MarkdownEditor value={markdown} onChange={(markdown) => edit({ markdown })} />
            <div className={`${styles.panelFooter} form-actions`}>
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
            if (!mutation.isPending)
              mutation.mutate('reset', { onSuccess: () => setResetOpen(false) });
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
