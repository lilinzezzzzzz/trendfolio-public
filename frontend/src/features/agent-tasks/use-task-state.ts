import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';

import { agentConnection } from '@/api/agent/connection';
import type { AgentMessage } from '@/api/agent/stream';
import {
  cancelAgentTask,
  readAgentTask,
  subscribeAgentTask,
  taskIsActive,
  type AgentTask,
} from '@/api/agent/tasks';
import { ApiError } from '@/api/client';

import { taskAccess } from './use-task-access';
import { taskActions } from './task-actions';

const MAX_STALLED_STREAMS = 3;
type StreamState = { status: 'following' | 'refreshing' } | { status: 'paused'; problem: string };

export function problemText(problem: unknown) {
  return problem instanceof Error ? problem.message : '无法读取 Codex 任务。';
}

export function useTaskState(scope: string | null, verified: boolean, conversationId?: string) {
  const cache = useQueryClient();
  const [task, setTask] = useState<AgentTask | null>(null);
  const [preview, setPreview] = useState<AgentMessage[]>([]);
  const [error, setError] = useState('');
  const reportFailure = useCallback(
    async (problem: unknown) => {
      setError(problemText(problem));
      if (problem instanceof ApiError && problem.code === 'AGENT_TASK_SCOPE_CHANGED') {
        await cache.invalidateQueries({ queryKey: agentConnection.queryKey });
      }
    },
    [cache],
  );
  const [reconnecting, setReconnecting] = useState(false);
  const [stream, setStream] = useState<StreamState>({ status: 'following' });
  const [cancelling, setCancelling] = useState(false);
  const cancelCommand = useRef<AbortController | null>(null);
  const latestTask = useRef<AgentTask | null>(null);
  const previewVersion = useRef(0);
  const adopt = useCallback(
    (next: AgentTask) => {
      const current = latestTask.current;
      const bound = conversationId ?? current?.conversation_id;
      if (next.task_scope_id !== scope || (bound != null && next.conversation_id !== bound)) {
        throw new ApiError('任务快照与当前会话不符。', 200, 'INVALID_TASK_SNAPSHOT');
      }
      if (current?.task_id === next.task_id && current.last_seq >= next.last_seq) return;
      if (current?.task_id !== next.task_id) {
        previewVersion.current = 0;
        setPreview([]);
      }
      latestTask.current = next;
      setTask(next);
    },
    [scope, conversationId],
  );

  useEffect(() => () => cancelCommand.current?.abort(), []);
  function clearTask() {
    latestTask.current = null;
    setTask(null);
    setPreview([]);
    setError('');
    setReconnecting(false);
    setStream({ status: 'following' });
  }

  const activeTaskId = verified && taskIsActive(task) ? task?.task_id : undefined;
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

  const actions = taskActions(
    task,
    verified ? scope : null,
    cancelling,
    stream.status === 'paused',
  );
  async function stop() {
    const current = latestTask.current;
    if (
      taskAccess(cache, scope) === 'blocked' ||
      !current ||
      current.task_id !== task?.task_id ||
      !taskActions(current, scope, !!cancelCommand.current, stream.status === 'paused').canCancel
    )
      return;
    if (conversationId && current.conversation_id !== conversationId) {
      setError('任务与当前会话不符，无法取消。');
      return;
    }
    const controller = new AbortController();
    cancelCommand.current = controller;
    setCancelling(true);
    try {
      const next = await cancelAgentTask(current, controller.signal);
      if (!controller.signal.aborted && latestTask.current?.task_id === current.task_id)
        adopt(next);
    } catch (problem) {
      if (!controller.signal.aborted && latestTask.current?.task_id === current.task_id) {
        await reportFailure(problem);
      }
    } finally {
      if (!controller.signal.aborted) {
        cancelCommand.current = null;
        setCancelling(false);
      }
    }
  }

  const hasTask = useCallback(() => latestTask.current !== null, []);
  return {
    ...actions,
    hasTask,
    adopt,
    clearTask,
    setError,
    reportFailure,
    isActive: () => taskIsActive(latestTask.current),
    task,
    preview,
    error,
    cancelling,
    reconnecting,
    stop,
    streamProblem: actions.canResumeStream && stream.status === 'paused' ? stream.problem : '',
    resumeStream: () => {
      if (
        taskAccess(cache, scope) === 'blocked' ||
        !actions.canResumeStream ||
        latestTask.current !== task
      )
        return;
      setReconnecting(true);
      setStream({ status: 'refreshing' });
    },
  };
}
