import { queryOptions } from '@tanstack/react-query';

import { ApiError, api, readApiResponse } from '@/api/client';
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
  queryFn: ({ signal }) => api<AgentConnection>('/agent/connection', { signal }),
});
export const agentConversationsKey = ['agent-conversations'] as const;

export const saveAgentSelection = (harness: AgentSelection['harness']) =>
  api<AgentConnection>('/agent/connection', {
    method: 'PUT',
    body: JSON.stringify({ harness }),
  });

export const listAgentConversations = (cursor: string | null, signal?: AbortSignal) =>
  api<AgentConversationPage>(
    cursor ? `/agent/conversations?${new URLSearchParams({ cursor })}` : '/agent/conversations',
    { signal },
  );

export const openCodexProject = (directory: string) =>
  `codex://threads/new?${new URLSearchParams({ path: directory })}`;

export const readAgentConversation = (id: string, cursor: string | null, signal?: AbortSignal) =>
  api<AgentConversationHistory>(
    `/agent/conversations/${encodeURIComponent(id)}${cursor ? `?${new URLSearchParams({ cursor })}` : ''}`,
    { signal },
  );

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
    case 'message': {
      const message = 'message' in event ? event.message : null;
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
  if (buffer) throw streamError(response, 'Codex 流式回复提前结束。');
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
    '/agent/messages/stream',
    (response) => readAgentStream(response, onUpdate),
    {
      method: 'POST',
      headers: { Accept: AGENT_STREAM_MEDIA_TYPE },
      body: JSON.stringify(message),
      signal,
    },
  );
}

export type AgentTask = components['schemas']['AgentTaskSnapshot'];
export type AgentTaskRequest = components['schemas']['AgentTaskSubmission'];
type AgentTaskPage = components['schemas']['AgentTaskPage'];
export type AgentTaskEvent =
  components['schemas']['AgentTaskStateEvent'] | components['schemas']['AgentTaskPreviewEvent'];

export function taskIsActive(task: AgentTask | null | undefined) {
  return task?.status === 'queued' || task?.status === 'running';
}

export const taskPath = (taskId: string) => `/agent/tasks/${encodeURIComponent(taskId)}`;

export const readAgentTask = (taskId: string, signal?: AbortSignal) =>
  api<AgentTask>(taskPath(taskId), { signal });

export const cancelAgentTask = (taskId: string, signal?: AbortSignal) =>
  api<AgentTask>(`${taskPath(taskId)}/cancel`, { method: 'POST', signal });

export const submitAgentTask = (request: AgentTaskRequest, signal?: AbortSignal) =>
  api<AgentTask>('/agent/tasks', { method: 'POST', body: JSON.stringify(request), signal });

export async function lookupAgentTask(
  identifiers: Pick<AgentTaskRequest, 'task_scope_id' | 'client_request_id'>,
  signal?: AbortSignal,
) {
  const page = await api<AgentTaskPage>(`/agent/tasks?${new URLSearchParams(identifiers)}`, {
    signal,
  });
  return page.tasks[0];
}

export async function findActiveConversationTask(id: string, signal?: AbortSignal) {
  const query = new URLSearchParams({ conversation_id: id, active: 'true' });
  const page = await api<AgentTaskPage>(`/agent/tasks?${query}`, { signal });
  return page.tasks[0];
}

export function subscribeAgentTask(
  id: string,
  afterSeq: number,
  signal: AbortSignal,
  onEvent: (event: AgentTaskEvent) => void,
) {
  const query = new URLSearchParams({ after_seq: String(afterSeq) });
  return readApiResponse(
    `${taskPath(id)}/events?${query}`,
    async (response) => {
      for await (const value of readJsonLines(response)) {
        const event = value as AgentTaskEvent | null;
        if (event?.type === 'state' && event.seq === event.task?.last_seq) onEvent(event);
        else if (
          event?.type === 'preview' &&
          Number.isInteger(event.version) &&
          Array.isArray(event.messages)
        )
          onEvent(event);
        else throw streamError(response, '任务事件格式无效。');
      }
    },
    { headers: { Accept: AGENT_STREAM_MEDIA_TYPE }, signal },
  );
}
