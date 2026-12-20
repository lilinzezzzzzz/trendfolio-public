import { ApiError, readApiResponse, requestJSON } from '@/api/client';
import type { components } from '@/types/api.generated';
import { AGENT_STREAM_MEDIA_TYPE, isAgentMessage, readJsonLines, streamError } from './stream';

type AgentConversationPage = components['schemas']['AgentConversationPage'];
type AgentConversationHistory = components['schemas']['AgentConversationHistory'];
type ChatMessage = components['schemas']['ChatMessage'];
export type AgentStreamUpdate =
  components['schemas']['AgentStreamMessage'] | components['schemas']['AgentStreamDelta'];
type AgentStreamEvent =
  | AgentStreamUpdate
  | components['schemas']['AgentStreamCompleted']
  | components['schemas']['AgentStreamError'];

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
