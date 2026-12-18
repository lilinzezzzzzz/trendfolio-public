import { IconChevronDown, IconChevronRight } from '@douyinfe/semi-icons';
import { Button, Modal } from '@douyinfe/semi-ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useId, useState } from 'react';

import type { AgentTask } from '@/api/agent/tasks';
import { ApiError } from '@/api/client';
import {
  archiveTargetResearch,
  readTargetResearch,
  type TargetResearchResult,
} from '@/api/research';
import { CodexAppLink } from '@/components/codex-app-link';
import { Feedback } from '@/components/feedback-message';
import { Failure, Loading } from '@/components/query-state';
import { EvidenceReview } from './evidence-review';
import { ScenarioCard } from './scenario-card';
import styles from './target-research.module.css';

export function ResearchResult({
  symbol,
  task,
  onReturn,
}: {
  symbol: string;
  task: AgentTask;
  onReturn: (() => void) | undefined;
}) {
  const [discardOpen, setDiscardOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [expanded, setExpanded] = useState(true);
  const detailsId = useId();
  const cache = useQueryClient();
  const resultKey = ['target-research-result', symbol, task.task_scope_id, task.task_id] as const;
  const result = useQuery({
    queryKey: resultKey,
    queryFn: ({ signal }) => readTargetResearch(symbol, task.task_id, signal),
  });
  async function updateArchiveStatus(noteId: string | null) {
    await cache.cancelQueries({ queryKey: resultKey, exact: true });
    cache.setQueryData<TargetResearchResult>(
      resultKey,
      (current) =>
        current && { ...current, archived_note_id: noteId, note_export_pending: noteId === null },
    );
  }
  const archive = useMutation({
    mutationFn: (repairExport: boolean) =>
      archiveTargetResearch(symbol, task.task_id, repairExport),
    onSuccess: ({ note_id }) => updateArchiveStatus(note_id),
    onError: (error) => {
      if (
        error instanceof ApiError &&
        (error.code === 'TARGET_RESEARCH_NOTE_EXPORT_FAILED' ||
          error.code === 'TARGET_RESEARCH_NOTE_EXPORT_CONFLICT')
      ) {
        return updateArchiveStatus(null);
      }
    },
  });
  const data = result.data;
  const noteId = data?.archived_note_id;
  const exportPending = !noteId && data?.note_export_pending;
  const returnAction = onReturn && (
    <>
      <Button disabled={archive.isPending} onClick={noteId ? onReturn : () => setDiscardOpen(true)}>
        返回材料准备
      </Button>
      <Modal
        title="放弃本次研究结果？"
        visible={discardOpen}
        centered
        width="min(440px, calc(100vw - 32px))"
        onCancel={() => setDiscardOpen(false)}
        onOk={() => {
          setDiscardOpen(false);
          onReturn();
        }}
        okText="放弃结果"
        okType="danger"
        cancelText="继续查看"
        cancelButtonProps={{ autoFocus: true }}
        closable={false}
        maskClosable={false}
      >
        放弃后，本页会清除任务回执。需要留档时，请继续查看本次结果。
      </Modal>
    </>
  );
  if (result.isPending) return <Loading />;
  if (result.error)
    return (
      <div className="content-stack">
        <Failure error={result.error} onRetry={() => void result.refetch()} />
        {returnAction && <div className="form-actions">{returnAction}</div>}
      </div>
    );
  if (!data) return null;

  const forecast = data.forecast;
  return (
    <div className="content-stack">
      <div className={styles.resultHeader}>
        <h3 className={styles.resultHeading}>
          <Button
            theme="borderless"
            type="tertiary"
            noHorizontalPadding
            icon={expanded ? <IconChevronDown aria-hidden /> : <IconChevronRight aria-hidden />}
            aria-expanded={expanded}
            aria-controls={detailsId}
            onClick={() => setExpanded((open) => !open)}
          >
            {expanded ? '收起预测结果' : '展开预测结果'}
          </Button>
        </h3>
        {(task.conversation_id || !noteId || onReturn) && (
          <div className={`form-actions ${styles.resultActions}`}>
            {task.conversation_id && <CodexAppLink conversationId={task.conversation_id} />}
            {returnAction}
            {!noteId && !exportPending && (
              <Button
                theme="solid"
                loading={archive.isPending}
                disabled={archive.isPending}
                onClick={() => archive.mutate(false)}
              >
                确认并留档
              </Button>
            )}
          </div>
        )}
      </div>
      {noteId && (
        <Feedback tone="success" title="研究笔记已留档">
          笔记 ID <code className={styles.identifier}>{noteId}</code>
        </Feedback>
      )}
      {exportPending ? (
        <Feedback
          tone="warning"
          title={archive.error?.message ?? '笔记已入库，本地文件需要重新导出。'}
        >
          <Button
            theme="outline"
            loading={archive.isPending}
            disabled={archive.isPending}
            onClick={() => setExportOpen(true)}
          >
            从数据库重新导出
          </Button>
        </Feedback>
      ) : (
        archive.error && <Feedback tone="error" title={archive.error.message} />
      )}
      <Modal
        title="重新导出研究笔记？"
        visible={exportOpen && exportPending}
        centered
        width="min(440px, calc(100vw - 32px))"
        onCancel={() => setExportOpen(false)}
        onOk={() => {
          setExportOpen(false);
          archive.mutate(true);
        }}
        okText="确认重新导出"
        cancelText="取消"
        cancelButtonProps={{ autoFocus: true }}
        maskClosable={false}
      >
        将从数据库重新生成笔记文件。确认后会替换不一致的本地导出文件。
      </Modal>
      <div id={detailsId} hidden={!expanded}>
        <div className="content-stack">
          <p>
            期限 {forecast.start_session} 至 {forecast.end_session} · 最后一日收盘后复核
          </p>
          <p>复核标准 · {forecast.verification}</p>
          <div className="card-grid">
            <ScenarioCard
              title="基准情景"
              variant="baseline"
              scenario={forecast.scenarios.baseline}
            />
            <ScenarioCard
              title="改善情景"
              variant="improvement"
              scenario={forecast.scenarios.improvement}
            />
            <ScenarioCard
              title="恶化情景"
              variant="deterioration"
              scenario={forecast.scenarios.deterioration}
            />
          </div>
          <EvidenceReview evidence={data.evidence} />
        </div>
      </div>
    </div>
  );
}
