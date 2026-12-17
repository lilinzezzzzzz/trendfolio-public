import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';

import {
  agentConnection,
  agentConversationsKey,
  cancelAgentTask,
  findActiveConversationTask,
  lookupAgentTask,
  readAgentTask,
  subscribeAgentTask,
  submitAgentTask,
  taskIsActive,
  type AgentMessage,
  type AgentTask,
  type AgentTaskRequest,
} from '@/api/agent';
import { ApiError } from '@/api/client';
import { submitTargetResearch, type TargetResearchSubmission } from '@/api/research';

const RETRY_WINDOW_MS = 30 * 24 * 60 * 60 * 1000;
const MAX_STALLED_STREAMS = 3;
type StreamState = { status: 'following' | 'refreshing' } | { status: 'paused'; problem: string };

type SubmissionReceipt = Pick<AgentTaskRequest, 'task_scope_id' | 'client_request_id'>;
type ReceiptLookupStatus = 'checking' | 'complete' | 'missing';
type TaskRequest = AgentTaskRequest | (TargetResearchSubmission & { symbol: string });
type TaskInput =
  | Pick<AgentTaskRequest, 'message' | 'conversation_id'>
  | { symbol: string; context_version: string };

const targetReceiptKey = (symbol: string) => `trendfolio.agent-task.target.${symbol}`;

function loadReceipt(key: string): SubmissionReceipt | null {
  try {
    const receipt = JSON.parse(sessionStorage.getItem(key) ?? 'null') as SubmissionReceipt | null;
    if (
      receipt &&
      typeof receipt.task_scope_id === 'string' &&
      typeof receipt.client_request_id === 'string'
    )
      return receipt;
  } catch {
    // A browser without session storage can still use the compatible send entry.
  }
  return null;
}

function problemText(problem: unknown) {
  return problem instanceof Error ? problem.message : '无法读取 Codex 任务。';
}

function definitiveRejection(problem: unknown) {
  return (
    problem instanceof ApiError &&
    [400, 401, 403, 409, 422].includes(problem.status) &&
    problem.code !== 'AGENT_TASK_SCOPE_CHANGED'
  );
}

export function useProjectAgentTask(conversationId: string | undefined, scope: string | null) {
  const task = useAgentTask({ conversationId, scope });
  return {
    ...task,
    submit: (message: string, nativeId: string | undefined) =>
      task.submit({ message, conversation_id: nativeId }),
  };
}

export function hasTargetResearchReceipt(symbol: string) {
  return loadReceipt(targetReceiptKey(symbol)) !== null;
}

export function useTargetAgentTask(symbol: string, scope: string | null) {
  const task = useAgentTask({ symbol, scope });
  return {
    ...task,
    submit: (contextVersion: string) => task.submit({ symbol, context_version: contextVersion }),
  };
}

function useAgentTask({
  conversationId,
  symbol,
  scope,
}: {
  conversationId?: string;
  symbol?: string;
  scope: string | null;
}) {
  const cache = useQueryClient();
  const [search, setSearch] = useSearchParams();
  const routeTaskId = symbol ? null : search.get('task');
  const storageKey = symbol
    ? targetReceiptKey(symbol)
    : `trendfolio.agent-task.${conversationId ?? 'new'}`;
  const [receipt, setReceipt] = useState(() => loadReceipt(storageKey));
  const [task, setTask] = useState<AgentTask | null>(null);
  const [preview, setPreview] = useState<AgentMessage[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [lookupVersion, setLookupVersion] = useState(0);
  const [lookupStatus, setLookupStatus] = useState<ReceiptLookupStatus>('checking');
  const [error, setError] = useState('');
  const [reconnecting, setReconnecting] = useState(false);
  const [stream, setStream] = useState<StreamState>({ status: 'following' });
  const [cancelling, setCancelling] = useState(false);
  const [pendingInput, setPendingInput] = useState<TaskRequest | null>(null);
  const pendingSince = useRef(0);
  const commands = useRef<AbortController | null>(null);
  const cancelCommand = useRef<AbortController | null>(null);
  const latestTask = useRef<AgentTask | null>(null);
  const previewVersion = useRef(0);
  const receiptRef = useRef(receipt);

  function saveReceipt(value: SubmissionReceipt | null) {
    if (value) sessionStorage.setItem(storageKey, JSON.stringify(value));
    else sessionStorage.removeItem(storageKey);
    receiptRef.current = value;
    setReceipt(value);
  }

  const adopt = useCallback(
    (next: AgentTask) => {
      if (next.task_scope_id !== scope) return;
      const current = latestTask.current;
      if (current?.task_id === next.task_id && current.last_seq >= next.last_seq) return;
      if (current?.task_id !== next.task_id) {
        previewVersion.current = 0;
        setPreview([]);
      }
      latestTask.current = next;
      setTask(next);
    },
    [scope],
  );

  useEffect(
    () => () => {
      commands.current?.abort();
      cancelCommand.current?.abort();
    },
    [],
  );

  useEffect(() => {
    const controller = new AbortController();
    const previous = receiptRef.current;
    const canRestore = () =>
      !controller.signal.aborted && !commands.current && receiptRef.current === previous;
    async function restore() {
      let outcome: ReceiptLookupStatus = 'complete';
      try {
        if (!scope || (previous && previous.task_scope_id !== scope)) return;
        // 提交成功后写入 URL 会再次触发此 effect，已绑定的任务无需按回执重新选择。
        if (previous && latestTask.current) return;
        const next = previous
          ? await lookupAgentTask(previous, controller.signal)
          : routeTaskId
            ? await readAgentTask({ task_id: routeTaskId, task_scope_id: scope }, controller.signal)
            : conversationId
              ? await findActiveConversationTask(conversationId, scope, controller.signal)
              : undefined;
        if (canRestore()) {
          if (next) adopt(next);
          else if (previous) outcome = 'missing';
        }
      } catch (problem) {
        if (canRestore()) setError(problemText(problem));
      } finally {
        if (canRestore()) setLookupStatus(outcome);
      }
    }
    void restore();
    return () => controller.abort();
  }, [adopt, conversationId, lookupVersion, routeTaskId, scope]);

  const activeTaskId = taskIsActive(task) ? task?.task_id : undefined;
  useEffect(() => {
    if (!activeTaskId || stream.status === 'paused') return;
    const controller = new AbortController();
    function pause(problem: string) {
      setReconnecting(false);
      setStream({ status: 'paused', problem });
    }
    async function refresh(current: AgentTask) {
      const next = await readAgentTask(current, controller.signal);
      if (controller.signal.aborted || latestTask.current?.task_id !== current.task_id) return;
      adopt(next);
    }
    async function follow(id: string) {
      let stalled = 0;
      while (!controller.signal.aborted && taskIsActive(latestTask.current)) {
        const current = latestTask.current;
        if (!current || current.task_id !== id) return;
        try {
          // 手动恢复先取权威快照，避免从同一游标反复回放坏事件。
          if (stream.status === 'refreshing') {
            await refresh(current);
            if (!controller.signal.aborted) {
              setStream({ status: 'following' });
              setReconnecting(false);
            }
            return;
          }
          await subscribeAgentTask(current, controller.signal, (event) => {
            if (controller.signal.aborted || latestTask.current?.task_id !== id) return;
            setReconnecting(false);
            if (event.type === 'state') adopt(event.task);
            else if (event.version > previewVersion.current) {
              previewVersion.current = event.version;
              setPreview(event.messages);
            }
          });
          if (
            !controller.signal.aborted &&
            taskIsActive(latestTask.current) &&
            latestTask.current?.task_id === id
          ) {
            await refresh(latestTask.current);
            stalled = latestTask.current.last_seq > current.last_seq ? 0 : stalled + 1;
          }
        } catch (problem) {
          if (controller.signal.aborted) return;
          if (problem instanceof ApiError && [401, 403, 404, 409].includes(problem.status)) {
            latestTask.current = null;
            setTask(null);
            setPreview([]);
            setError(problemText(problem));
            void cache.invalidateQueries({ queryKey: agentConnection.queryKey });
            return;
          }
          if (
            stream.status === 'refreshing' ||
            (problem instanceof ApiError &&
              ['INVALID_STREAM', 'INVALID_TASK_SNAPSHOT', 'INVALID_JSON'].includes(problem.code))
          ) {
            pause(problemText(problem));
            return;
          }
          if (problem instanceof ApiError && problem.code === 'STREAM_INTERRUPTED') {
            stalled = latestTask.current?.last_seq === current.last_seq ? stalled + 1 : 0;
          }
        }
        if (controller.signal.aborted || !taskIsActive(latestTask.current)) return;
        if (stalled >= MAX_STALLED_STREAMS) {
          pause('任务流多次提前结束，请重新连接任务。');
          return;
        }
        setReconnecting(true);
        // Yield before reconnecting, including after an empty or prematurely closed stream.
        await new Promise<void>((resolve) => window.setTimeout(resolve, 1000));
      }
    }
    void follow(activeTaskId);
    return () => controller.abort();
  }, [activeTaskId, adopt, cache, stream.status]);

  const terminal = task && !taskIsActive(task) ? task : null;
  useEffect(() => {
    if (!terminal) return;
    if (terminal.conversation_id) {
      void cache.invalidateQueries({ queryKey: ['agent-conversation', terminal.conversation_id] });
    }
    void cache.invalidateQueries({ queryKey: agentConversationsKey });
  }, [cache, terminal]);

  useEffect(() => {
    if (!symbol && !conversationId && task && routeTaskId !== task.task_id) {
      setSearch({ task: task.task_id }, { replace: true });
    }
  }, [conversationId, routeTaskId, setSearch, symbol, task]);

  async function sendRequest(input: TaskRequest, attempt: 'initial' | 'retry') {
    if (commands.current) return;
    const controller = new AbortController();
    commands.current = controller;
    setPendingInput(input);
    setSubmitting(true);
    setError('');
    setStream({ status: 'following' });
    setReconnecting(false);
    let accepted = false;
    let outcome: ReceiptLookupStatus = 'complete';
    try {
      let next: AgentTask;
      if ('symbol' in input) {
        const { symbol: target, ...request } = input;
        next = await submitTargetResearch(target, request, controller.signal);
      } else {
        next = await submitAgentTask(input, controller.signal);
      }
      if (!controller.signal.aborted) {
        adopt(next);
        accepted = true;
      }
    } catch (problem) {
      if (controller.signal.aborted) return;
      if (definitiveRejection(problem)) {
        // An earlier request may have succeeded before this retry was rejected.
        if (attempt === 'initial') {
          saveReceipt(null);
          setPendingInput(null);
        }
        setError(problemText(problem));
      } else {
        try {
          const next = await lookupAgentTask(
            {
              task_scope_id: input.task_scope_id,
              client_request_id: input.client_request_id,
            },
            controller.signal,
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
          if (!controller.signal.aborted) setError(problemText(lookupError));
        }
      }
    } finally {
      if (!controller.signal.aborted) {
        commands.current = null;
        setSubmitting(false);
        setLookupStatus(outcome);
      }
    }
    if (accepted) setPendingInput(null);
    return accepted;
  }

  async function submit(input: TaskInput) {
    if (!scope || commands.current || taskIsActive(latestTask.current)) return false;
    const identifiers = { task_scope_id: scope, client_request_id: crypto.randomUUID() };
    try {
      // Persist only the identifiers before issuing the potentially accepted POST.
      saveReceipt(identifiers);
    } catch {
      setError('浏览器无法保存任务回执，请允许此标签页使用会话存储。');
      return false;
    }
    latestTask.current = null;
    setTask(null);
    setPreview([]);
    pendingSince.current = Date.now();
    return sendRequest({ ...identifiers, ...input }, 'initial');
  }

  async function stop() {
    const current = latestTask.current;
    if (!current || !taskIsActive(current) || current.cancel_requested || cancelCommand.current)
      return;
    const controller = new AbortController();
    cancelCommand.current = controller;
    setCancelling(true);
    try {
      const next = await cancelAgentTask(current, controller.signal);
      if (!controller.signal.aborted && latestTask.current?.task_id === current.task_id)
        adopt(next);
    } catch (problem) {
      if (!controller.signal.aborted) setError(problemText(problem));
    } finally {
      if (!controller.signal.aborted) {
        cancelCommand.current = null;
        setCancelling(false);
      }
    }
  }

  const scopeChanged = !!receipt && receipt.task_scope_id !== scope;
  const unresolved = !task && !!(receipt || routeTaskId) && !submitting;
  const input = pendingInput;
  return {
    task,
    preview,
    error,
    cancelling,
    reconnecting,
    streamProblem: taskIsActive(task) && stream.status === 'paused' ? stream.problem : '',
    resumeStream: () => {
      setReconnecting(true);
      setStream({ status: 'refreshing' });
    },
    scopeChanged,
    submitting,
    unresolved,
    restoring: !!scope && lookupStatus === 'checking',
    receiptNotFound: lookupStatus === 'missing',
    pending: submitting || taskIsActive(task),
    canRetry:
      unresolved &&
      !scopeChanged &&
      !!input &&
      receipt?.client_request_id === input.client_request_id,
    retry: () => {
      if (!input || Date.now() - pendingSince.current >= RETRY_WINDOW_MS) {
        setPendingInput(null);
        return;
      }
      return sendRequest(input, 'retry');
    },
    lookup: () => {
      setError('');
      setLookupStatus('checking');
      setLookupVersion((version) => version + 1);
    },
    clear: () => {
      try {
        saveReceipt(null);
        setPendingInput(null);
        latestTask.current = null;
        setTask(null);
        setPreview([]);
        setError('');
        setLookupStatus('complete');
        if (!symbol) setSearch({}, { replace: true });
      } catch {
        setError('浏览器无法清除待确认回执。');
      }
    },
    submit,
    stop,
  };
}
