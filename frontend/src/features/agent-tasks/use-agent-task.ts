import { useCallback, useEffect, useRef, useState } from 'react';
import { lookupAgentTask, taskIsActive, type AgentTask } from '@/api/agent/tasks';
import { ApiError } from '@/api/client';
import { loadReceipt, storeReceipt, type SubmissionReceipt } from './task-receipt';
import { matchesScope, receiptActions, RETRY_WINDOW_MS } from './task-actions';
import { useTaskAccess } from './use-task-access';
import { useTaskState, problemText } from './use-task-state';

type ReceiptLookupStatus = 'checking' | 'complete' | 'missing';
type SendTask = (receipt: SubmissionReceipt, signal: AbortSignal) => Promise<AgentTask>;
type PendingSubmission = { receipt: SubmissionReceipt; send: SendTask; startedAt: number };

function definitiveRejection(problem: unknown) {
  return problem instanceof ApiError && [400, 401, 403, 409, 422].includes(problem.status);
}

// 使用方按任务身份与范围挂载。重试只复用内存中的原提交，刷新后仅凭回执回查。
export function useAgentTask({
  scope,
  submissionEnabled,
  conversationId,
  storageKey,
  hasReference = false,
  restoreTask,
}: {
  scope: string | null;
  submissionEnabled: boolean;
  conversationId?: string;
  storageKey: string;
  hasReference?: boolean;
  restoreTask?: (scope: string, signal: AbortSignal) => Promise<AgentTask | undefined>;
}) {
  const { verified, currentAccess, whenVerified } = useTaskAccess(scope);
  const { hasTask, adopt, clearTask, setError, reportFailure, isActive, ...state } = useTaskState(
    scope,
    verified,
    conversationId,
  );
  const { task } = state;
  const [receipt, setReceipt] = useState(() => loadReceipt(storageKey));
  const [submitting, setSubmitting] = useState(false);
  const [lookupVersion, setLookupVersion] = useState(0);
  const [lookupStatus, setLookupStatus] = useState<ReceiptLookupStatus>('checking');
  const [pendingInput, setPendingInput] = useState<PendingSubmission | null>(null);
  // 30 天超过浏览器单次定时器上限。到期仅释放重试输入，保留回执供回查。
  useEffect(() => {
    if (!pendingInput) return;
    let timer: number;
    function schedule(deadline: number) {
      const remaining = deadline - Date.now();
      if (remaining <= 0) {
        setPendingInput((current) => (current === pendingInput ? null : current));
        return;
      }
      timer = window.setTimeout(() => schedule(deadline), Math.min(remaining, 2147483647));
    }
    schedule(pendingInput.startedAt + RETRY_WINDOW_MS);
    return () => window.clearTimeout(timer);
  }, [pendingInput]);
  const lookupPending = useRef(false);
  const commands = useRef<AbortController | null>(null);
  const receiptRef = useRef(receipt);
  // 新建页的追问也可能已有原生会话。回查沿用提交时的绑定，不将会话或正文写入回执。
  const receiptConversation = useRef(conversationId);
  // 只在当前页面内关联原提交，刷新或从 URL 恢复的任务不触发确认回调。
  const confirmation = useRef<{ receipt: SubmissionReceipt; accept: () => void } | null>(null);
  const confirmSubmission = useCallback(
    (confirmed: SubmissionReceipt) => {
      if (receiptRef.current !== confirmed) return;
      setPendingInput(null);
      const pending = confirmation.current;
      if (pending?.receipt !== confirmed) return;
      confirmation.current = null;
      pending.accept();
    },
    [setPendingInput],
  );

  function saveReceipt(value: SubmissionReceipt | null) {
    storeReceipt(storageKey, value);
    confirmation.current = null;
    receiptRef.current = value;
    setReceipt(value);
  }
  useEffect(() => () => commands.current?.abort(), []);
  useEffect(() => {
    const controller = new AbortController();
    const previous = receiptRef.current;
    const canRestore = () =>
      !controller.signal.aborted && !commands.current && receiptRef.current === previous;
    async function restore() {
      let outcome: ReceiptLookupStatus = 'complete';
      try {
        if (!scope || !matchesScope(scope, previous) || !canRestore()) return;
        // 提交成功后写入 URL 会再次触发此 effect，已绑定的任务无需按回执重新选择。
        if (previous && hasTask()) return;
        const next = previous
          ? await lookupAgentTask(previous, controller.signal, receiptConversation.current)
          : await restoreTask?.(scope, controller.signal);
        if (canRestore()) {
          if (next) {
            adopt(next);
            if (previous) confirmSubmission(previous);
          } else if (previous) outcome = 'missing';
        }
      } catch (problem) {
        if (canRestore()) await reportFailure(problem);
      } finally {
        if (canRestore()) {
          lookupPending.current = false;
          setLookupStatus(outcome);
        }
      }
    }
    const unsubscribe = whenVerified(() => void restore());
    return () => {
      unsubscribe?.();
      controller.abort();
    };
  }, [
    adopt,
    confirmSubmission,
    hasTask,
    lookupVersion,
    restoreTask,
    scope,
    reportFailure,
    whenVerified,
  ]);

  async function sendRequest(input: PendingSubmission, attempt: 'initial' | 'retry') {
    if (commands.current) return;
    const controller = new AbortController();
    commands.current = controller;
    setPendingInput(input);
    setSubmitting(true);
    setError('');

    let accepted = false;
    let outcome: ReceiptLookupStatus = 'complete';
    try {
      const next = await input.send(input.receipt, controller.signal);
      if (!controller.signal.aborted) {
        adopt(next);
        accepted = true;
      }
    } catch (problem) {
      if (controller.signal.aborted) return;
      if (problem instanceof ApiError && problem.code === 'AGENT_TASK_SCOPE_CHANGED') {
        // 范围已失效，保留原回执，先重新确认连接，避免用旧范围立即回查。
        await reportFailure(problem);
        return false;
      }
      if (definitiveRejection(problem)) {
        // 重试被拒绝时，首次请求仍可能已经受理，必须保留原回执。
        if (attempt === 'initial') {
          setPendingInput(null);
          try {
            saveReceipt(null);
          } catch {
            setError(`${problemText(problem)} 浏览器无法清除本次回执。`);
            return false;
          }
        }
        setError(problemText(problem));
      } else {
        try {
          if (currentAccess() === 'blocked') return false;
          const next = await lookupAgentTask(
            input.receipt,
            controller.signal,
            receiptConversation.current,
          );
          if (!controller.signal.aborted) {
            if (next) {
              adopt(next);
              accepted = true;
            } else {
              outcome = 'missing';
            }
          }
        } catch (lookupError) {
          if (!controller.signal.aborted) await reportFailure(lookupError);
        }
      }
    } finally {
      if (!controller.signal.aborted) {
        commands.current = null;
        setSubmitting(false);
        setLookupStatus(outcome);
      }
    }
    if (accepted) confirmSubmission(input.receipt);
    return accepted;
  }

  const restoring = verified && !!scope && lookupStatus === 'checking';
  const actions = receiptActions({
    scope,
    receipt,
    hasReference,
    hasTask: !!task,
    submitting,
    restoring,
    submissionEnabled,
    verified,
    pendingReceipt: pendingInput?.receipt,
  });
  function commandBlocked() {
    return (
      lookupPending.current || !!commands.current || receiptRef.current !== receipt || isActive()
    );
  }

  async function submit(send: SendTask, nativeId?: string, onAccepted?: () => void) {
    if (
      !scope ||
      !submissionEnabled ||
      currentAccess() !== 'tasks' ||
      actions.unresolved ||
      restoring ||
      commandBlocked()
    )
      return false;
    const identifiers = { task_scope_id: scope, client_request_id: crypto.randomUUID() };
    try {
      // 发出请求前仅持久化两个标识，原始输入只留在当前页面内存中。
      saveReceipt(identifiers);
    } catch {
      setError('浏览器无法保存任务回执，请允许此标签页使用会话存储。');
      return false;
    }
    if (onAccepted) confirmation.current = { receipt: identifiers, accept: onAccepted };
    receiptConversation.current = conversationId ?? nativeId;
    clearTask();
    return sendRequest({ receipt: identifiers, send, startedAt: Date.now() }, 'initial');
  }

  return {
    ...state,
    ...actions,
    verified,
    currentAccess,
    submitting,
    restoring,
    receiptNotFound: lookupStatus === 'missing',
    pending: submitting || taskIsActive(task),
    retry: () => {
      const input = pendingInput;
      if (
        currentAccess() !== 'tasks' ||
        !actions.canRetry ||
        !input ||
        commandBlocked() ||
        hasTask()
      )
        return;
      if (Date.now() - input.startedAt >= RETRY_WINDOW_MS) {
        setPendingInput(null);
        return;
      }
      return sendRequest(input, 'retry');
    },
    lookup: () => {
      if (currentAccess() === 'blocked' || !actions.canLookup || commandBlocked() || hasTask())
        return;
      lookupPending.current = true;
      setError('');
      setLookupStatus('checking');
      setLookupVersion((version) => version + 1);
    },
    clear: () => {
      if (commandBlocked() || (!actions.canClearReceipt && !task)) return false;
      try {
        saveReceipt(null);
        setPendingInput(null);
        clearTask();
        setLookupStatus('complete');
        return true;
      } catch {
        setError('浏览器无法清除待确认回执。');
        return false;
      }
    },
    submit,
  };
}
