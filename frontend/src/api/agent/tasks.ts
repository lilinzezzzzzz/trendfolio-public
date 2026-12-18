import {
  ApiError,
  type ApiPath,
  type RequestOptions,
  parseJsonResponse,
  readApiResponse,
} from '@/api/client';
import type { components } from '@/types/api.generated';

import { AGENT_STREAM_MEDIA_TYPE, readJsonLines, streamError } from './stream';
import {
  isRecord,
  isTaskEvent,
  isTaskSnapshot,
  type AgentTask,
  type AgentTaskEvent,
  type ExpectedTask,
  type Subscription,
  type TaskIdentity,
} from './task-validation';

export type { AgentTask };
export type AgentTaskRequest = components['schemas']['AgentTaskSubmission'];

export function taskIsActive(task: AgentTask | null | undefined) {
  return task?.status === 'queued' || task?.status === 'running';
}

const taskPath = (taskId: string) => `/api/v1/agent/tasks/${encodeURIComponent(taskId)}` as const;

function invalidSnapshot(response: Response) {
  return new ApiError(
    '任务快照无效或与当前任务不符。',
    response.status,
    'INVALID_TASK_SNAPSHOT',
    response.headers.get('X-Request-ID') ?? undefined,
  );
}

export function requestAgentTask(path: ApiPath, expected: ExpectedTask, init: RequestOptions) {
  return readApiResponse(
    path,
    async (response) => {
      const task = parseJsonResponse(response, await response.text());
      if (!isTaskSnapshot(task, expected) || task.last_seq < (expected.last_seq ?? 0)) {
        throw invalidSnapshot(response);
      }
      return task;
    },
    init,
  );
}

export const readAgentTask = (
  current: TaskIdentity & { last_seq?: number },
  signal?: AbortSignal,
) => requestAgentTask(taskPath(current.task_id), current, { signal });

export const cancelAgentTask = (current: Subscription, signal?: AbortSignal) =>
  requestAgentTask(`${taskPath(current.task_id)}/cancel`, current, { method: 'POST', signal });

export const submitAgentTask = (request: AgentTaskRequest, signal?: AbortSignal) =>
  requestAgentTask('/api/v1/agent/tasks', request, {
    method: 'POST',
    body: request,
    signal,
  });

function firstTask(
  query: URLSearchParams,
  expected: ExpectedTask,
  active: boolean,
  signal?: AbortSignal,
) {
  return readApiResponse(
    `/api/v1/agent/tasks?${query}`,
    async (response) => {
      const page = parseJsonResponse(response, await response.text());
      if (!isRecord(page) || !Array.isArray(page.tasks) || (!active && page.tasks.length > 1)) {
        throw invalidSnapshot(response);
      }
      if (!page.tasks.length) return undefined;
      const task: unknown = page.tasks[0];
      if (!isTaskSnapshot(task, expected) || (active && !taskIsActive(task))) {
        throw invalidSnapshot(response);
      }
      return task;
    },
    { signal },
  );
}

export async function lookupAgentTask(
  identifiers: Pick<AgentTaskRequest, 'task_scope_id' | 'client_request_id'>,
  signal?: AbortSignal,
  conversationId?: string,
) {
  return firstTask(
    new URLSearchParams(identifiers),
    {
      task_scope_id: identifiers.task_scope_id,
      conversation_id: conversationId,
    },
    false,
    signal,
  );
}

export async function findActiveConversationTask(id: string, scope: string, signal?: AbortSignal) {
  const query = new URLSearchParams({ conversation_id: id, active: 'true' });
  return firstTask(query, { task_scope_id: scope, conversation_id: id }, true, signal);
}

export function subscribeAgentTask(
  subscription: Subscription,
  signal: AbortSignal,
  onEvent: (event: AgentTaskEvent) => void,
) {
  const query = new URLSearchParams({ after_seq: String(subscription.last_seq) });
  return readApiResponse(
    `${taskPath(subscription.task_id)}/events?${query}`,
    async (response) => {
      let sequence = subscription.last_seq;
      let previewVersion = 0;
      let expected = subscription;
      for await (const event of readJsonLines(response)) {
        if (!isTaskEvent(event, expected)) throw streamError(response, '任务事件格式无效。');
        // 预览可以合并或重放，不能用它推进持久状态的重连游标。
        if (event.type === 'preview') {
          if (event.version <= previewVersion) continue;
          previewVersion = event.version;
        } else {
          if (event.seq <= sequence) continue;
          if (event.seq !== sequence + 1) throw streamError(response, '任务事件序号不连续。');
          sequence = event.seq;
          // 新任务可能在订阅中途才取得原生会话 ID，后续快照必须沿用它。
          expected = event.task;
        }
        onEvent(event);
        if (event.type === 'state' && !taskIsActive(event.task)) return;
      }
    },
    { headers: { Accept: AGENT_STREAM_MEDIA_TYPE }, signal },
  );
}
