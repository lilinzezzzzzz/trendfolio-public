import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';

import { invalidateAgentConversations } from '@/api/agent/cache';
import { streamAgentMessage } from '@/api/agent/conversations';
import type { AgentMessage } from '@/api/agent/stream';
import { statusToast } from '@/lib/status-toast';
import { applyStreamUpdate } from './message-merge';

export function useLegacyAgentStream() {
  const cache = useQueryClient();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const request = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      // 页内离开仅断开 UI，已发出的请求仍应完成并刷新原会话缓存。
      request.current = null;
    },
    [],
  );

  async function send(message: string, nativeId?: string) {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    const active = () => request.current === controller && !controller.signal.aborted;
    setPending(true);
    setError('');
    setMessages([]);
    try {
      const conversationId = await streamAgentMessage(
        { message, conversation_id: nativeId },
        controller.signal,
        (event) => {
          if (active()) setMessages((current) => applyStreamUpdate(current, event));
        },
      );
      if (active()) return conversationId;
    } catch (problem) {
      if (active()) setError(problem instanceof Error ? problem.message : 'Codex 回复失败。');
    } finally {
      if (request.current === controller) {
        request.current = null;
        setPending(false);
      }
      void invalidateAgentConversations(cache, nativeId);
    }
  }

  function stop() {
    const controller = request.current;
    if (!controller || controller.signal.aborted) return;
    controller.abort();
    statusToast.info('已请求停止回复。');
  }

  return { pending, error, messages, send, stop };
}
