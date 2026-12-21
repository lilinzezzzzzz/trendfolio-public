import { Button } from '@douyinfe/semi-ui';
import { useMutation, useQuery, type UseMutationResult } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';

import { agentConnection } from '@/api/agent/connection';
import { taskIsActive } from '@/api/agent/tasks';
import { prepareTargetResearch, type TargetResearchEvidence } from '@/api/target-research';
import { Section } from '@/components/content-section';
import { Feedback } from '@/components/feedback-message';
import { Failure } from '@/components/query-state';
import { EvidenceReview } from './evidence-review';
import { ResearchResult } from './research-result';
import { useTargetAgentTask } from './use-target-agent-task';

const statusLabels = {
  queued: '研究已排队',
  running: 'Codex 正在研究',
  succeeded: '回复已通过结构与引用校验',
  failed: '研究失败',
  cancelled: '研究已取消',
  interrupted: '研究已中断',
};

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
        <Failure
          error={connection.error}
          retrying={connection.isFetching}
          onRetry={() => void connection.refetch()}
        />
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
  const flow = useTargetAgentTask(symbol, scope, enabled && maySubmit);
  const evidence = prepare.data;
  const blocked = evidence?.gaps.some((gap) => gap.blocking);
  const task = flow.task;
  const mayPrepare = enabled && !task && !flow.pending && !flow.restoring && !flow.unresolved;

  function returnToPreparation() {
    if (flow.clear()) prepare.reset();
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
    : flow.submitting && !flow.verified
      ? '正在重新核验 Codex 连接…'
      : flow.submitting
        ? '正在确认提交回执'
        : flow.canClearReceipt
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
                    !enabled ||
                    !flow.verified ||
                    !maySubmit ||
                    prepare.isPending ||
                    prepare.isError ||
                    flow.restoring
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
          <Button theme="outline" disabled={!flow.canCancel} onClick={() => void flow.stop()}>
            取消研究
          </Button>
        </div>
      )}
      {flow.unresolved && flow.restoring && <p className="meta">正在查询原任务…</p>}
      {flow.canClearReceipt && (
        <div className="form-actions">
          {flow.canLookup && <Button onClick={flow.lookup}>查询原任务</Button>}
          {flow.canRetry && <Button onClick={() => void flow.retry()}>重试原提交</Button>}
          <Button theme="borderless" onClick={flow.clear}>
            关闭回执
          </Button>
        </div>
      )}
      {task?.status === 'succeeded' ? (
        <ResearchResult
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
