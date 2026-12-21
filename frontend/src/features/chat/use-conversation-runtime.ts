import { useExternalStoreRuntime } from '@assistant-ui/react';
import { useEffect, useLayoutEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';

import { useConversationHistory } from './use-conversation-history';
import { useLegacyAgentStream } from './use-legacy-agent-stream';
import { useProjectAgentTask } from './use-project-agent-task';

export interface ConversationOptions {
  drafts: React.RefObject<Map<string, string>>;
  id?: string;
  taskScope: string | null;
  taskSubmissionEnabled: boolean;
}

export function useConversationRuntime({
  id,
  drafts,
  taskScope,
  taskSubmissionEnabled,
}: ConversationOptions) {
  const navigate = useNavigate();
  const task = useProjectAgentTask(id, taskScope, taskSubmissionEnabled);
  const legacy = useLegacyAgentStream();
  const pending = legacy.pending || task.pending;
  // 新建页的任务结束后即可使用原生 ID 追问，不依赖历史请求成功。
  const nativeId = id ?? (!task.pending ? (task.task?.conversation_id ?? undefined) : undefined);
  const live = legacy.pending || !task.task ? legacy.messages : task.preview;
  const { history, messages, title, lastTurn, visibleId } = useConversationHistory(
    nativeId,
    taskScope,
    pending,
    live,
  );
  const sendDisabled =
    !task.verified || (!!id && !history.data) || task.unresolved || task.restoring;
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  function openConversation(conversationId: string) {
    void navigate(`/chat/conversations/${encodeURIComponent(conversationId)}`, { replace: true });
  }

  async function send(text: string) {
    const message = text.trim();
    if (pending || sendDisabled || !message) return;
    if (task.currentAccess() !== (taskSubmissionEnabled ? 'tasks' : 'legacy')) return;
    const composer = runtime.thread.composer;
    const clearSentDraft = () => {
      if (mounted.current && composer.getState().text === text) composer.setText('');
    };
    if (taskSubmissionEnabled) {
      await task.submit(message, nativeId, clearSentDraft);
      return;
    }
    const createdId = await legacy.send(message, nativeId);
    if (!mounted.current || !createdId) return;
    clearSentDraft();
    if (!id) openConversation(createdId);
  }

  const runtime = useExternalStoreRuntime({
    messages,
    convertMessage: ({ id, role, text }) => ({ id, role, content: text }),
    isRunning: pending,
    isSendDisabled: sendDisabled,
    onNew: ({ content }) => {
      const part = content[0];
      return part?.type === 'text' ? send(part.text) : Promise.resolve();
    },
    onCancel: async () => {
      if (legacy.pending) legacy.stop();
      else await task.stop();
    },
  });

  // 组件按账号范围重新挂载时，仅原会话和原范围可恢复未确认正文。
  useLayoutEffect(() => {
    if (!taskScope) return;
    const key = JSON.stringify([id, taskScope]);
    const composer = runtime.thread.composer;
    const stored = drafts.current;
    const draft = stored.get(key);
    if (draft) composer.setText(draft);
    stored.delete(key);
    return () => {
      const text = composer.getState().text;
      if (text) stored.set(key, text);
    };
  }, [runtime, drafts, id, taskScope]);
  return {
    runtime,
    task,
    history,
    title: title ?? (id ? 'Codex 会话' : '新建对话'),
    lastTurn,
    visibleId,
    hasMessages: messages.length > 0,
    pending,
    legacyError: legacy.error,
    stopDisabled: !legacy.pending && !task.canCancel,
    openNativeConversation: () => {
      if (!visibleId) return;
      task.clear();
      openConversation(visibleId);
    },
  };
}
