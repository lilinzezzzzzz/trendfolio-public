import { IconPlus } from '@douyinfe/semi-icons';
import { Button } from '@douyinfe/semi-ui';
import { useEffect, useRef, useState } from 'react';

import { ApiError, api } from '@/api/client';
import { Feedback } from '@/components/feedback-message';
import { IconActionTooltip } from '@/components/icon-action-tooltip';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { ChatComposer } from '@/features/chat/chat-composer';
import type { components } from '@/types/api.generated';
import styles from './chat-page.module.css';

type ChatReply = components['schemas']['ChatReply'];
type Turn = { id: number; question: string; answer: string };

export default function ChatPage() {
  const [conversationId, setConversationId] = useState<string>();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState('');
  const [pending, setPending] = useState(false);
  const [ended, setEnded] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const request = useRef<AbortController | null>(null);
  const composer = useRef<HTMLFormElement>(null);
  const latest = useRef<HTMLDivElement>(null);

  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (turns.length) latest.current?.scrollIntoView({ block: 'nearest' });
  }, [turns.length]);

  async function send() {
    const message = draft.trim();
    if (!message || ended || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setPending(true);
    setError('');
    setNotice('');
    try {
      const result = await api<ChatReply>('/chat/messages', {
        method: 'POST',
        body: JSON.stringify({ message, conversation_id: conversationId }),
        signal: controller.signal,
      });
      setConversationId(result.conversation_id);
      setTurns((current) => [
        ...current,
        { id: current.length + 1, question: message, answer: result.reply },
      ]);
      setDraft('');
    } catch (problem) {
      if (controller.signal.aborted) return;
      setError(problem instanceof Error ? problem.message : 'Codex 回复失败，请重试。');
      if (
        conversationId &&
        !(
          problem instanceof ApiError &&
          ['CHAT_BUSY', 'UNAUTHORIZED', 'INVALID_ORIGIN'].includes(problem.code)
        )
      ) {
        setEnded(true);
      }
    } finally {
      request.current = null;
      setPending(false);
    }
  }

  function newChat() {
    setConversationId(undefined);
    setTurns([]);
    setEnded(false);
    setError('');
    setNotice('已新建对话。');
    composer.current?.querySelector('textarea')?.focus();
  }

  return (
    <div className="page-stack">
      <header className="page-toolbar">
        <h1 className="sr-only">临时对话</h1>
        <Breadcrumbs parents={[{ label: 'Codex 对话', to: '/chat' }]} current="临时对话" />
        <IconActionTooltip label="新建对话">
          <Button
            theme="outline"
            icon={<IconPlus aria-hidden />}
            disabled={pending}
            onClick={newChat}
          />
        </IconActionTooltip>
      </header>
      <section className={`${styles.chat} ${styles.temporaryChat}`} aria-label="Codex 对话内容">
        <p className="secondary-text small-text">
          消息通过本机 Codex 发送给模型服务。请勿输入账户信息或密钥。
        </p>
        <div className={styles.transcript} role="log" aria-label="消息" aria-live="polite">
          {turns.map((turn) => (
            <div className={styles.turn} key={turn.id}>
              <div className={`${styles.message} ${styles.user}`}>
                <strong>你</strong>
                <div className={styles.text}>{turn.question}</div>
              </div>
              <div className={styles.message}>
                <strong>Codex</strong>
                <div className={styles.text}>{turn.answer}</div>
              </div>
            </div>
          ))}
          <div ref={latest} />
        </div>
        {pending && <Feedback title="Codex 正在回复" />}
        {notice && <Feedback title={notice} />}
        {error && <Feedback tone="error" title={error} />}
        {ended && !pending && (
          <p className="secondary-text">新建对话后可以继续发送，输入框中的文字会保留。</p>
        )}
        <ChatComposer
          formRef={composer}
          draft={draft}
          pending={pending}
          disabled={ended}
          onChange={setDraft}
          onSend={() => void send()}
          onStop={() => {
            request.current?.abort();
            setEnded(true);
            setNotice('已请求停止回复。');
          }}
        />
      </section>
    </div>
  );
}
