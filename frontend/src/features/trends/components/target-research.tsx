import { IconChevronDown, IconChevronRight } from '@douyinfe/semi-icons';
import { Button, Modal } from '@douyinfe/semi-ui';
import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
} from '@tanstack/react-query';
import { useId, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';

import { agentConnection, taskIsActive, type AgentTask } from '@/api/agent';
import { ApiError } from '@/api/client';
import {
  archiveTargetResearch,
  prepareTargetResearch,
  readTargetResearch,
  type TargetResearchEvidence,
  type TargetResearchResult,
} from '@/api/research';
import { CodexAppLink } from '@/components/codex-app-link';
import { Section } from '@/components/content-section';
import { Feedback } from '@/components/feedback-message';
import { Failure, Loading } from '@/components/query-state';
import { useTargetAgentTask } from '@/features/chat/use-project-agent-task';
import { marketTimestamp } from '@/lib/format';
import type { components } from '@/types/api.generated';

import { forecastDirectionLabels } from '../format';
import badgeStyles from './trend-badge.module.css';
import styles from './target-research.module.css';

type Scenario = components['schemas']['ForecastScenario'];

const statusLabels = {
  queued: '研究已排队',
  running: 'Codex 正在研究',
  succeeded: '回复已通过结构与引用校验',
  failed: '研究失败',
  cancelled: '研究已取消',
  interrupted: '研究已中断',
};

function EvidenceReview({ evidence }: { evidence: TargetResearchEvidence }) {
  const lastBar = evidence.qfq.at(-1);
  return (
    <div className="content-stack">
      <h3>冻结资料</h3>
      <dl className="evidence-grid meta">
        <div>
          <dt>前复权日线截止</dt>
          <dd>
            {marketTimestamp(evidence.evidence_cutoff)} · {evidence.qfq.length} 个交易日
          </dd>
        </div>
        <div>
          <dt>日线来源与采集时间</dt>
          <dd>
            {lastBar?.source ?? '暂无'} · {marketTimestamp(lastBar?.fetched_at)}
          </dd>
        </div>
        <div>
          <dt>交易日历</dt>
          <dd>{evidence.calendar_source ?? '待核实'}</dd>
        </div>
        <div>
          <dt>预测交易日</dt>
          <dd>{evidence.forecast_sessions.join('、') || '待核实'}</dd>
        </div>
        <div>
          <dt>研究框架与日线策略</dt>
          <dd>
            {evidence.framework_version} · 日线修订 {evidence.strategy_revision}
          </dd>
        </div>
      </dl>
      {!!evidence.gaps.length && (
        <ul className="bullet-list">
          {evidence.gaps.map((gap) => (
            <li key={gap.reason}>
              {gap.blocking ? '需补齐后提交' : '待核实'} · {gap.reason}
            </li>
          ))}
        </ul>
      )}
      <details className="disclosure">
        <summary>查看证据明细与版本</summary>
        <pre className={styles.evidence}>{JSON.stringify(evidence, null, 2)}</pre>
      </details>
    </div>
  );
}

function ScenarioCard({
  title,
  variant,
  scenario,
}: {
  title: string;
  variant: 'baseline' | 'improvement' | 'deterioration';
  scenario: Scenario;
}) {
  return (
    <article className={`forecast-card ${styles.scenarioCard}`} data-variant={variant}>
      <div className="section-heading">
        <h4>{title}</h4>
        <span className={badgeStyles.badge} data-tone={scenario.direction}>
          {forecastDirectionLabels[scenario.direction]}
        </span>
      </div>
      <dl className={styles.scenarioMeta}>
        <div className={styles.scenarioMetaItem}>
          <dt>成立条件</dt>
          <dd>{scenario.condition}</dd>
        </div>
        <div className={styles.scenarioMetaItem}>
          <dt>情景判断</dt>
          <dd>{scenario.outlook}</dd>
        </div>
        <div className={styles.scenarioMetaItem}>
          <dt>失效条件</dt>
          <dd>{scenario.invalidation}</dd>
        </div>
      </dl>
      <div className={styles.evidenceBlock}>
        <p className={styles.evidenceLabel}>支持证据</p>
        <ul className="bullet-list small-text">
          {scenario.supporting_evidence.map((claim, index) => (
            <li key={index}>
              {claim.observation}
              <span className={styles.refPill}>{claim.ref}</span>
            </li>
          ))}
        </ul>
      </div>
      <div className={styles.evidenceBlock}>
        <p className={styles.evidenceLabel}>反向证据</p>
        <ul className="bullet-list small-text">
          {scenario.opposing_evidence.map((claim, index) => (
            <li key={index}>
              {claim.observation}
              <span className={styles.refPill}>{claim.ref}</span>
            </li>
          ))}
        </ul>
      </div>
    </article>
  );
}

function Result({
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
          <div className="forecast-grid">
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

export function TargetResearch({
  symbol,
  enabled,
  onShowMaterials,
}: {
  symbol: string;
  enabled: boolean;
  onShowMaterials: () => void;
}) {
  const connection = useQuery(agentConnection);
  const prepare = useMutation({ mutationFn: () => prepareTargetResearch(symbol) });
  const scope = connection.data?.task_scope_id ?? null;
  return (
    <TargetResearchFlow
      key={scope ?? 'unavailable'}
      symbol={symbol}
      scope={scope}
      enabled={enabled}
      maySubmit={!!connection.data?.task_submission_enabled}
      prepare={prepare}
      onShowMaterials={onShowMaterials}
    >
      {connection.error && (
        <Failure error={connection.error} onRetry={() => void connection.refetch()} />
      )}
      {enabled && connection.data && !connection.data.task_submission_enabled && (
        <p className="meta">
          提交需要可用的本机 Codex 任务连接。 <Link to="/settings">查看本地设置</Link>
        </p>
      )}
    </TargetResearchFlow>
  );
}

function TargetResearchFlow({
  symbol,
  scope,
  enabled,
  maySubmit,
  prepare,
  onShowMaterials,
  children,
}: {
  symbol: string;
  scope: string | null;
  enabled: boolean;
  maySubmit: boolean;
  prepare: UseMutationResult<TargetResearchEvidence, Error, void>;
  onShowMaterials: () => void;
  children: ReactNode;
}) {
  const flow = useTargetAgentTask(symbol, scope);
  const evidence = prepare.data;
  const blocked = evidence?.gaps.some((gap) => gap.blocking);
  const task = flow.task;
  const mayPrepare = enabled && !task && !flow.pending && !flow.restoring && !flow.unresolved;

  function returnToPreparation() {
    flow.clear();
    prepare.reset();
  }

  const receiptStatus = flow.scopeChanged
    ? '需要原 Codex 账号和工作区才能查询该回执。'
    : flow.receiptNotFound
      ? '当前找不到原任务，回执可能已过期。'
      : '尚未确认原任务是否已受理。';
  const status = task
    ? flow.reconnecting
      ? '连接已断开，正在恢复任务状态'
      : task.cancel_requested && taskIsActive(task)
        ? '已请求取消，等待 Codex 确认'
        : statusLabels[task.status]
    : flow.submitting
      ? '正在确认提交回执'
      : flow.unresolved && !flow.restoring
        ? receiptStatus
        : '';

  return (
    <Section
      title="Codex 趋势研究"
      aria-label="Codex 趋势研究"
      surface="card"
      actions={
        mayPrepare && (
          <Button
            theme={evidence ? 'outline' : 'solid'}
            loading={prepare.isPending}
            disabled={prepare.isPending}
            onClick={() => prepare.mutate()}
          >
            {evidence ? '重新准备材料' : '准备研究材料'}
          </Button>
        )
      }
    >
      {children}
      {!enabled && <p className="meta">新研究提交已暂停，可查看已有任务与结果。</p>}
      {prepare.error && <Feedback tone="error" title={prepare.error.message} />}
      {evidence && !task && !flow.submitting && !flow.unresolved && (
        <>
          <EvidenceReview evidence={evidence} />
          {blocked ? (
            <Button theme="borderless" onClick={onShowMaterials}>
              查看行情资料
            </Button>
          ) : (
            <>
              <p className="secondary-text">确认后将这份冻结证据发送给 Codex。</p>
              <div className="form-actions">
                <Button
                  theme="solid"
                  disabled={
                    !enabled || !maySubmit || prepare.isPending || prepare.isError || flow.restoring
                  }
                  onClick={() => void flow.submit(evidence.context_version)}
                >
                  确认并提交给 Codex
                </Button>
              </div>
            </>
          )}
        </>
      )}
      <div role="status" className="meta">
        {!flow.streamProblem && status}
      </div>
      {flow.streamProblem && (
        <Feedback tone="error" title={flow.streamProblem}>
          <Button onClick={flow.resumeStream}>重新连接任务</Button>
        </Feedback>
      )}
      {flow.error && <Feedback tone="error" title={flow.error} />}
      {task?.error_message && <Feedback tone="error" title={task.error_message} />}
      {taskIsActive(task) && (
        <div className="form-actions">
          <Button
            theme="outline"
            disabled={flow.cancelling || task?.cancel_requested}
            onClick={() => void flow.stop()}
          >
            取消研究
          </Button>
        </div>
      )}
      {flow.unresolved && flow.restoring && <p className="meta">正在查询原任务…</p>}
      {flow.unresolved && !flow.restoring && (
        <div className="form-actions">
          <Button onClick={flow.lookup}>查询原任务</Button>
          {enabled && flow.canRetry && (
            <Button onClick={() => void flow.retry()}>重试原提交</Button>
          )}
          <Button theme="borderless" onClick={flow.clear}>
            关闭回执
          </Button>
        </div>
      )}
      {task?.status === 'succeeded' ? (
        <Result
          key={task.task_id}
          symbol={symbol}
          task={task}
          onReturn={enabled ? returnToPreparation : undefined}
        />
      ) : (
        task &&
        !flow.pending &&
        enabled && (
          <div className="form-actions">
            <Button onClick={returnToPreparation}>返回材料准备</Button>
          </div>
        )
      )}
    </Section>
  );
}
