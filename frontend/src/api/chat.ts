import { requestJSON } from '@/api/client';
import type { components } from '@/types/api.generated';

export function sendTemporaryMessage(
  message: string,
  conversationId: string | undefined,
  signal: AbortSignal,
) {
  const body: components['schemas']['ChatMessage'] = { message, conversation_id: conversationId };
  return requestJSON<components['schemas']['ChatReply']>('/api/v1/chat/messages', {
    method: 'POST',
    body,
    signal,
  });
}
