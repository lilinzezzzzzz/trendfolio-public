import { queryOptions } from '@tanstack/react-query';

import {
  ApiError,
  requestJSON,
  type ApiPath,
  type RequestOptions,
  parseJsonResponse,
  readApiResponse,
} from '@/api/client';
import type { components } from '@/types/api.generated';

export type AgentConnection = components['schemas']['AgentConnection'];
export type AgentMessage = components['schemas']['AgentMessage'];
type AgentSelection = components['schemas']['AgentSelection'];
type AgentConversationPage = components['schemas']['AgentConversationPage'];
type AgentConversationHistory = components['schemas']['AgentConversationHistory'];
type ChatMessage = components['schemas']['ChatMessage'];
export type AgentStreamUpdate =
  components['schemas']['AgentStreamMessage'] | components['schemas']['AgentStreamDelta'];
type AgentStreamEvent =
  | AgentStreamUpdate
  | components['schemas']['AgentStreamCompleted']
  | components['schemas']['AgentStreamError'];

const AGENT_STREAM_MEDIA_TYPE = 'application/jsonl';
const MAX_STREAM_LINE_LENGTH = 1_000_000;

export const agentConnection = queryOptions({
  queryKey: ['agent-connection'],
  queryFn: ({ signal }) => requestJSON<AgentConnection>('/api/v1/agent/connection', { signal }),
});
export const agentConversationsKey = ['agent-conversations'] as const;

export const saveAgentSelection = (harness: AgentSelection['harness']) =>
  requestJSON<AgentConnection>('/api/v1/agent/connection', {
    method: 'PUT',
    body: { harness },
  });

export const listAgentConversations = (cursor: string | null, signal?: AbortSignal) =>
  requestJSON<AgentConversationPage>(
    cursor
      ? `/api/v1/agent/conversations?${new URLSearchParams({ cursor })}`
      : '/api/v1/agent/conversations',
    { signal },
  );

export const readAgentConversation = (id: string, cursor: string | null, signal?: AbortSignal) =>
  requestJSON<AgentConversationHistory>(
    `/api/v1/agent/conversations/${encodeURIComponent(id)}${cursor ? `?${new URLSearchParams({ cursor })}` : ''}`,
    { signal },
  );

function isAgentMessage(message: unknown): message is AgentMessage {
  return (
    !!message &&
    typeof message === 'object' &&
    'id' in message &&
    typeof message.id === 'string' &&
    'role' in message &&
    (message.role === 'user' || message.role === 'assistant') &&
    'text' in message &&
    typeof message.text === 'string'
  );
}

function isStreamEvent(event: unknown): event is AgentStreamEvent {
  if (!event || typeof event !== 'object' || !('type' in event)) return false;

  switch (event.type) {
    case 'delta':
      return (
        'message_id' in event &&
        typeof event.message_id === 'string' &&
        'text' in event &&
        typeof event.text === 'string'
      );
    case 'message':
      return 'message' in event && isAgentMessage(event.message);
    case 'completed':
      return 'conversation_id' in event && typeof event.conversation_id === 'string';
    case 'error':
      return (
        'code' in event &&
        typeof event.code === 'string' &&
        'message' in event &&
        typeof event.message === 'string' &&
        'status_code' in event &&
        typeof event.status_code === 'number'
      );
    default:
      return false;
  }
}

function streamError(response: Response, message: string) {
  return new ApiError(
    message,
    response.status,
    'INVALID_STREAM',
    response.headers.get('X-Request-ID') ?? undefined,
  );
}

async function* readJsonLines(response: Response): AsyncGenerator<unknown> {
  if (
    !response.body ||
    response.headers.get('Content-Type')?.split(';')[0] !== AGENT_STREAM_MEDIA_TYPE
  ) {
    throw streamError(response, '无法读取 Codex 流式回复。');
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += value;
      let newline = buffer.indexOf('\n');
      while (newline !== -1 && newline <= MAX_STREAM_LINE_LENGTH) {
        const line = buffer.slice(0, newline);
        buffer = buffer.slice(newline + 1);
        try {
          yield JSON.parse(line) as unknown;
        } catch {
          throw streamError(response, 'Codex 回复格式无效。');
        }
        newline = buffer.indexOf('\n');
      }
      if (buffer.length > MAX_STREAM_LINE_LENGTH) {
        throw streamError(response, 'Codex 回复超过单条事件长度。');
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
  // 连接在行中间结束时不能确认该事件，也不能用它推进重连游标。
  if (buffer)
    throw new ApiError(
      'Codex 流式回复提前结束。',
      response.status,
      'STREAM_INTERRUPTED',
      response.headers.get('X-Request-ID') ?? undefined,
    );
}

async function readAgentStream(response: Response, onUpdate: (event: AgentStreamUpdate) => void) {
  const requestId = response.headers.get('X-Request-ID') ?? undefined;
  for await (const event of readJsonLines(response)) {
    if (!isStreamEvent(event)) throw streamError(response, 'Codex 回复格式无效。');
    if (event.type === 'completed') return event.conversation_id;
    if (event.type === 'error') {
      throw new ApiError(event.message, event.status_code, event.code, requestId);
    }
    onUpdate(event);
  }
  throw new ApiError(
    'Codex 回复连接已中断，请刷新会话。',
    response.status,
    'STREAM_INTERRUPTED',
    requestId,
  );
}

export function streamAgentMessage(
  message: ChatMessage,
  signal: AbortSignal,
  onUpdate: (event: AgentStreamUpdate) => void,
) {
  return readApiResponse(
    '/api/v1/agent/messages/stream',
    (response) => readAgentStream(response, onUpdate),
    {
      method: 'POST',
      headers: { Accept: AGENT_STREAM_MEDIA_TYPE },
      body: message,
      signal,
    },
  );
}

export type AgentTask = components['schemas']['AgentTaskSnapshot'];
export type AgentTaskRequest = components['schemas']['AgentTaskSubmission'];
export type AgentTaskEvent =
  components['schemas']['AgentTaskStateEvent'] | components['schemas']['AgentTaskPreviewEvent'];

export function taskIsActive(task: AgentTask | null | undefined) {
  return task?.status === 'queued' || task?.status === 'running';
}

export const taskPath = (taskId: string) =>
  `/api/v1/agent/tasks/${encodeURIComponent(taskId)}` as const;

type TaskIdentity = Pick<AgentTask, 'task_id' | 'task_scope_id'> &
  Partial<Pick<AgentTask, 'conversation_id'>>;
type Subscription = TaskIdentity & Pick<AgentTask, 'last_seq'>;
type ExpectedTask = Pick<AgentTask, 'task_scope_id'> &
  Partial<Pick<AgentTask, 'task_id' | 'last_seq' | 'conversation_id'>>;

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

const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const taskStatuses = new Set<string>([
  'queued',
  'running',
  'succeeded',
  'failed',
  'cancelled',
  'interrupted',
] satisfies AgentTask['status'][]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function isTimestamp(value: unknown) {
  if (
    typeof value !== 'string' ||
    !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(
      value,
    ) ||
    !Number.isFinite(Date.parse(value))
  )
    return false;
  // 单独核对本地日期，避免时区转换跨日，也拒绝被 Date.parse 归一化的 2 月 31 日。
  const date = value.slice(0, 10);
  return new Date(date).toISOString().slice(0, 10) === date;
}

function isTaskSnapshot(task: unknown, expected: ExpectedTask): task is AgentTask {
  return (
    isRecord(task) &&
    typeof task.last_seq === 'number' &&
    Number.isSafeInteger(task.last_seq) &&
    task.last_seq > 0 &&
    typeof task.task_id === 'string' &&
    (expected.task_id === undefined || task.task_id === expected.task_id) &&
    uuid.test(task.task_id) &&
    typeof task.task_scope_id === 'string' &&
    task.task_scope_id === expected.task_scope_id &&
    /^[0-9a-f]{64}$/.test(task.task_scope_id) &&
    (task.conversation_id === null ||
      (typeof task.conversation_id === 'string' && uuid.test(task.conversation_id))) &&
    (expected.conversation_id == null || task.conversation_id === expected.conversation_id) &&
    typeof task.status === 'string' &&
    taskStatuses.has(task.status) &&
    typeof task.cancel_requested === 'boolean' &&
    (task.error_code === null || typeof task.error_code === 'string') &&
    (task.error_message === null || typeof task.error_message === 'string') &&
    isTimestamp(task.created_at) &&
    isTimestamp(task.updated_at)
  );
}

function isTaskEvent(value: unknown, subscription: Subscription): value is AgentTaskEvent {
  if (!isRecord(value)) return false;
  if (value.type === 'state') {
    return isTaskSnapshot(value.task, subscription) && value.seq === value.task.last_seq;
  }
  if (
    value.type !== 'preview' ||
    typeof value.version !== 'number' ||
    !Number.isSafeInteger(value.version) ||
    value.version <= 0 ||
    !Array.isArray(value.messages)
  )
    return false;
  const ids = new Set<string>();
  for (const message of value.messages) {
    if (!isAgentMessage(message) || ids.has(message.id)) return false;
    ids.add(message.id);
  }
  return true;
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
