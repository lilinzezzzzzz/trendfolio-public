import type { SubmissionReceipt } from './task-receipt';
import { taskIsActive, type AgentTask } from '@/api/agent/tasks';

export const RETRY_WINDOW_MS = 30 * 24 * 60 * 60 * 1000;

export function matchesScope(scope: string | null, receipt: SubmissionReceipt | null) {
  return !!scope && (!receipt || receipt.task_scope_id === scope);
}

export function receiptActions({
  scope,
  receipt,
  hasReference,
  hasTask,
  submitting,
  restoring,
  submissionEnabled,
  verified,
  pendingReceipt,
}: {
  scope: string | null;
  receipt: SubmissionReceipt | null;
  hasReference: boolean;
  hasTask: boolean;
  submitting: boolean;
  restoring: boolean;
  submissionEnabled: boolean;
  verified: boolean;
  pendingReceipt?: SubmissionReceipt;
}) {
  const unresolved = !hasTask && !!(receipt || hasReference) && !submitting;
  const canClearReceipt = unresolved && !restoring;
  const canLookup = verified && canClearReceipt && matchesScope(scope, receipt);
  return {
    unresolved,
    canClearReceipt,
    canLookup,
    scopeChanged: !!receipt && !matchesScope(scope, receipt),
    // 原提交闭包只属于当前内存中的回执，不能用于从存储重新读取的副本。
    canRetry: canLookup && submissionEnabled && !!receipt && receipt === pendingReceipt,
  };
}

export function taskActions(
  task: AgentTask | null,
  scope: string | null,
  cancelling: boolean,
  paused: boolean,
) {
  const active = taskIsActive(task) && !!scope && task?.task_scope_id === scope;
  return {
    canCancel: active && !cancelling && !task?.cancel_requested,
    // 取消仅代表请求已送出，仍需跟踪服务端终态。
    canResumeStream: active && paused,
  };
}
