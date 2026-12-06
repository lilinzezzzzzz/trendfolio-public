import {
  AssistantRuntimeProvider,
  MessagePrimitive,
  ThreadPrimitive,
  useAuiState,
  useExternalStoreRuntime,
} from '@assistant-ui/react';
import { MarkdownTextPrimitive } from '@assistant-ui/react-markdown';
import { IconExternalOpen, IconRefresh } from '@douyinfe/semi-icons';
import { Button } from '@douyinfe/semi-ui';
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import remarkGfm from 'remark-gfm';

import {
  agentConnection,
  agentConversationsKey,
  readAgentConversation,
  streamAgentMessage,
  type AgentMessage,
} from '@/api/agent';
import { Feedback } from '@/components/feedback-message';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { IconActionTooltip } from '@/components/icon-action-tooltip';
import { EmptyState, Failure, Loading } from '@/components/query-state';
import { ChatComposer } from '@/features/chat/chat-composer';
import { useProjectAgentTask } from '@/features/chat/use-project-agent-task';
import styles from './chat-page.module.css';

function ConversationMarkdown() {
  const footnotePrefix = `chat-${useId()}-`;

  return (
    <MarkdownTextPrimitive
      className={styles.markdown}
      skipHtml
      smooth={false}
      defer
      remarkPlugins={[remarkGfm]}
      remarkRehypeOptions={{ clobberPrefix: footnotePrefix }}
      components={{
        h1: ({ children }) => <h2>{children}</h2>,
        img: ({ alt }) => <span>{alt}</span>,
        table: ({ children }) => (
          <div className={styles.markdownTable} role="region" aria-label="消息表格" tabIndex={0}>
            <table>{children}</table>
          </div>
        ),
      }}
    />
  );
}

function ConversationMessage() {
  const isUser = useAuiState((state) => state.message.role === 'user');

  return (
    <MessagePrimitive.Root className={`${styles.message} ${isUser ? styles.user : ''}`}>
      <strong>{isUser ? '你' : 'Codex'}</strong>
      <MessagePrimitive.Parts components={{ Text: ConversationMarkdown }} />
    </MessagePrimitive.Root>
  );
}

function ProjectConversation({
  id,
  taskScope,
  taskSubmissionEnabled,
}: {
  id?: string;
  taskScope: string | null;
  taskSubmissionEnabled: boolean;
}) {
  const navigate = useNavigate();
  const cache = useQueryClient();
  const [draft, setDraft] = useState('');
  const [legacyPending, setLegacyPending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [streamMessages, setStreamMessages] = useState<AgentMessage[]>([]);
  const request = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  const task = useProjectAgentTask(id, taskScope);
  const pending = legacyPending || task.pending;
  const nativeId = id ?? (!task.pending ? (task.task?.conversation_id ?? undefined) : undefined);
  const history = useInfiniteQuery({
    queryKey: ['agent-conversation', nativeId, taskScope],
    queryFn: ({ pageParam, signal }) => readAgentConversation(nativeId ?? '', pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    enabled: !!nativeId,
    refetchOnMount: 'always',
    refetchOnWindowFocus: pending ? false : 'always',
    retry: false,
  });
  const title = history.data?.pages[0]?.conversation.title ?? (id ? 'Codex 会话' : '新建对话');
  const lastTurn = history.data?.pages[0]?.last_turn_status;
  const pages = history.data?.pages;
  const liveMessages = legacyPending || !task.task ? streamMessages : task.preview;
  const messages = useMemo(() => {
    const saved =
      pages
        ?.slice()
        .reverse()
        .flatMap((page) => page.messages) ?? [];
    const savedIds = new Set(saved.map((message) => message.id));
    return [...saved, ...liveMessages.filter((message) => !savedIds.has(message.id))];
  }, [pages, liveMessages]);
  const sendDisabled = (!!id && !history.data) || task.unresolved || task.restoring;
  const visibleId = history.data ? nativeId : undefined;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  async function send(text: string) {
    const message = text.trim();
    if (pending || sendDisabled || request.current || !message) return;
    if (taskSubmissionEnabled) {
      if (await task.submit(message, nativeId)) setDraft('');
      return;
    }
    const controller = new AbortController();
    request.current = controller;
    setLegacyPending(true);
    setError('');
    setNotice('');
    setStreamMessages([]);
    try {
      const conversationId = await streamAgentMessage(
        { message, conversation_id: nativeId },
        controller.signal,
        (event) => {
          if (!mounted.current) return;
          setStreamMessages((current) => {
            const messageId = event.type === 'message' ? event.message.id : event.message_id;
            const index = current.findIndex((entry) => entry.id === messageId);
            const update: AgentMessage =
              event.type === 'message'
                ? event.message
                : {
                    id: messageId,
                    role: 'assistant',
                    text: (current[index]?.text ?? '') + event.text,
                  };
            if (index < 0) return [...current, update];
            const next = current.slice();
            next[index] = update;
            return next;
          });
        },
      );
      if (mounted.current) setDraft('');
      if (!id && mounted.current) {
        void navigate(`/chat/conversations/${encodeURIComponent(conversationId)}`, {
          replace: true,
        });
      }
    } catch (problem) {
      if (mounted.current && !controller.signal.aborted) {
        setError(problem instanceof Error ? problem.message : 'Codex 回复失败。');
      }
    } finally {
      request.current = null;
      if (mounted.current) setLegacyPending(false);
      if (nativeId) void cache.invalidateQueries({ queryKey: ['agent-conversation', nativeId] });
      void cache.invalidateQueries({ queryKey: agentConversationsKey });
    }
  }

  const runtime = useExternalStoreRuntime({
    messages,
    convertMessage: ({ id: messageId, role, text }) => ({ id: messageId, role, content: text }),
    isRunning: pending,
    isSendDisabled: sendDisabled,
    onNew: ({ content }) => {
      const part = content[0];
      return part?.type === 'text' ? send(part.text) : Promise.resolve();
    },
    onCancel: () => {
      if (!legacyPending) return task.stop();
      request.current?.abort();
      setNotice('已请求停止回复。');
      return Promise.resolve();
    },
  });

  return (
    <div className={`page-stack ${styles.projectConversation}`}>
      <header className="page-toolbar">
        <h1 className="sr-only">{title}</h1>
        <Breadcrumbs parents={[{ label: '项目会话', to: '/chat' }]} current={title} />
        {visibleId && (
          <div className="inline-controls" role="group" aria-label="会话操作">
            <IconActionTooltip label="刷新消息">
              <Button
                type="tertiary"
                theme="outline"
                icon={
                  <IconRefresh
                    aria-hidden
                    className={history.isFetching ? 'is-spinning' : undefined}
                  />
                }
                aria-busy={history.isFetching}
                disabled={history.isFetching || pending}
                onClick={() => void history.refetch()}
              />
            </IconActionTooltip>
            <IconActionTooltip label="在 Codex App 中打开">
              <a
                className={`action-link ${styles.openAppLink}`}
                href={`codex://threads/${visibleId}`}
              >
                <IconExternalOpen aria-hidden />
              </a>
            </IconActionTooltip>
          </div>
        )}
      </header>
      <AssistantRuntimeProvider runtime={runtime}>
        <ThreadPrimitive.Root className={styles.chat} role="region" aria-label="项目对话内容">
          {id && history.isPending && <Loading />}
          {(id || task.task?.status === 'succeeded') && history.isError && (
            <Failure error={history.error} onRetry={() => void history.refetch()} />
          )}
          {history.hasNextPage && (
            <Button disabled={history.isFetching} onClick={() => void history.fetchNextPage()}>
              加载更早的消息
            </Button>
          )}
          {messages.length > 0 && (
            <ThreadPrimitive.Viewport className={styles.transcript} role="log" aria-label="消息">
              <ThreadPrimitive.Messages>{() => <ConversationMessage />}</ThreadPrimitive.Messages>
            </ThreadPrimitive.Viewport>
          )}
          {pending && (
            <Feedback
              title={
                task.cancelling || task.task?.cancel_requested
                  ? '正在取消 Codex 任务'
                  : task.submitting
                    ? '正在确认提交'
                    : task.reconnecting
                      ? '正在重新连接任务'
                      : task.task?.status === 'queued'
                        ? '任务已受理'
                        : 'Codex 正在回复'
              }
            />
          )}
          {task.task?.status === 'cancelled' && <Feedback title="任务已取消" />}
          {task.task?.error_message && <Feedback tone="warning" title={task.task.error_message} />}
          {task.error && <Feedback tone="error" title={task.error} />}
          {task.unresolved && !task.restoring && (
            <>
              <Feedback
                tone="warning"
                title={
                  task.scopeChanged
                    ? '当前 Codex 账号或工作区无法读取原提交'
                    : '尚未确认原提交是否已受理'
                }
              />
              <div className="inline-controls">
                {!task.scopeChanged && <Button onClick={task.lookup}>再次查找</Button>}
                {task.canRetry && <Button onClick={() => void task.retry()}>重试原提交</Button>}
                <Button onClick={task.clear}>清除本页回执</Button>
              </div>
            </>
          )}
          {!id && task.task && !task.pending && (
            <div className="inline-controls">
              {visibleId && (
                <Button
                  onClick={() => {
                    task.clear();
                    void navigate(`/chat/conversations/${encodeURIComponent(visibleId)}`, {
                      replace: true,
                    });
                  }}
                >
                  打开原生会话
                </Button>
              )}
              <Button onClick={task.clear}>新建对话</Button>
            </div>
          )}
          {!pending && lastTurn === 'interrupted' && (
            <Feedback tone="warning" title="上一轮已中断，未生成完整回复" />
          )}
          {!pending && lastTurn === 'failed' && <Feedback tone="warning" title="上一轮生成失败" />}
          {notice && <Feedback title={notice} />}
          {error && <Feedback tone="error" title={error} />}
          <ChatComposer
            draft={draft}
            pending={pending}
            disabled={sendDisabled}
            stopDisabled={task.submitting || task.cancelling || task.task?.cancel_requested}
            onChange={setDraft}
            onSend={() => runtime.thread.append(draft.trim())}
            onStop={() => runtime.thread.cancelRun()}
          />
        </ThreadPrimitive.Root>
      </AssistantRuntimeProvider>
    </div>
  );
}

export default function ProjectConversationPage() {
  const { conversationId } = useParams();
  const connection = useQuery({ ...agentConnection, refetchOnWindowFocus: 'always' });
  if (connection.isPending) return <Loading />;
  if (connection.isError)
    return <Failure error={connection.error} onRetry={() => void connection.refetch()} />;
  if (!connection.data?.harness) {
    return (
      <EmptyState>
        <Link to="/settings">在本地设置选择 Codex</Link>
      </EmptyState>
    );
  }
  const taskScope = connection.data.task_scope_id ?? null;
  return (
    <ProjectConversation
      key={`${conversationId ?? 'new'}:${taskScope ?? 'legacy'}`}
      id={conversationId}
      taskScope={taskScope}
      taskSubmissionEnabled={connection.data.task_submission_enabled ?? false}
    />
  );
}
