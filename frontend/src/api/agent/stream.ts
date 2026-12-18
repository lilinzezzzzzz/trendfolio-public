import { ApiError } from '@/api/client';
import type { components } from '@/types/api.generated';

export type AgentMessage = components['schemas']['AgentMessage'];

export const AGENT_STREAM_MEDIA_TYPE = 'application/jsonl';
const MAX_STREAM_LINE_LENGTH = 1_000_000;

export function isAgentMessage(message: unknown): message is AgentMessage {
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

export function streamError(response: Response, message: string) {
  return new ApiError(
    message,
    response.status,
    'INVALID_STREAM',
    response.headers.get('X-Request-ID') ?? undefined,
  );
}

export async function* readJsonLines(response: Response): AsyncGenerator<unknown> {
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
