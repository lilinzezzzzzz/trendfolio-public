import { AssistantRuntimeProvider, ThreadPrimitive } from '@assistant-ui/react';
import { IconComment } from '@douyinfe/semi-icons';
import { Button, Select } from '@douyinfe/semi-ui';
import { useQuery } from '@tanstack/react-query';
import { useId, useRef } from 'react';
import { Link, useParams } from 'react-router-dom';

import { agentConnection } from '@/api/agent/connection';
import { AddButton } from '@/components/add-button';
import { CodexAppLink } from '@/components/codex-app-link';
import { Feedback } from '@/components/feedback-message';
import { codexNavigationItem } from '@/components/layout/navigation';
import { Breadcrumbs } from '@/components/page-breadcrumbs';
import { EmptyState, Failure, Loading } from '@/components/query-state';
import { RefreshButton } from '@/components/refresh-button';
import { ConversationMessage } from './conversation-message';
import { useConversationWidth, widthOptions } from './conversation-preferences';
import { ProjectChatComposer } from './project-chat-composer';
import { useConversationRuntime, type ConversationOptions } from './use-conversation-runtime';
import styles from './chat-page.module.css';

function ProjectConversation(
  options: ConversationOptions & { connectionFailure: React.ReactNode },
) {
  const { id } = options;
  const { width, changeWidth } = useConversationWidth();
  const widthLabelId = useId();
  const {
    runtime,
    task,
    history,
    title,
    lastTurn,
    visibleId,
    hasMessages,
    pending,
    legacyError,
    stopDisabled,
    openNativeConversation,
  } = useConversationRuntime(options);

  return (
    <div className={styles.projectConversation}>
      <header className="page-toolbar">
        <h1 className="sr-only">{title}</h1>
        <Breadcrumbs parents={[codexNavigationItem]} current={title} />
        <div className="inline-controls" role="group" aria-label="会话操作">
          <span id={widthLabelId} className="sr-only">
            对话宽度
          </span>
          <Select
            aria-labelledby={widthLabelId}
            className={styles.widthSelect}
            optionList={widthOptions}
            value={width}
            onChange={changeWidth}
          />
          {visibleId && (
            <>
              <RefreshButton
                label="刷新消息"
                busy={history.isFetching}
                disabled={history.isFetching || pending}
                onClick={() => void history.refetch()}
              />
              <CodexAppLink conversationId={visibleId} />
            </>
          )}
        </div>
      </header>
      <AssistantRuntimeProvider runtime={runtime}>
        <ThreadPrimitive.Root
          className={styles.projectChat}
          data-width={width}
          role="region"
          aria-label="项目对话内容"
        >
          {options.connectionFailure}
          {!task.verified && !options.connectionFailure && (
            <p role="status">正在重新核验 Codex 连接…</p>
          )}
          {id && history.isPending && <Loading />}
          {(id || task.task?.status === 'succeeded') && history.isError && (
            <Failure error={history.error} onRetry={() => void history.refetch()} />
          )}
          {history.hasNextPage && (
            <Button disabled={history.isFetching} onClick={() => void history.fetchNextPage()}>
              加载更早的消息
            </Button>
          )}
          {hasMessages ? (
            <ThreadPrimitive.Viewport className={styles.transcript} role="log" aria-label="消息">
              <ThreadPrimitive.Messages>{() => <ConversationMessage />}</ThreadPrimitive.Messages>
            </ThreadPrimitive.Viewport>
          ) : (
            !id &&
            !pending &&
            !legacyError &&
            !task.unresolved && (
              <div className={styles.welcome}>
                <span className={styles.welcomeIcon} aria-hidden>
                  <IconComment size="extra-large" />
                </span>
                <p className={styles.welcomeTitle}>开始一段新的项目对话</p>
                <p className="small-text">
                  可围绕当前仓库的 ETF 研究标的、策略文档或分析结论直接向 Codex 提问。
                </p>
              </div>
            )
          )}
          {task.streamProblem && (
            <Feedback tone="error" title={task.streamProblem}>
              <Button onClick={task.resumeStream}>重新连接任务</Button>
            </Feedback>
          )}
          {pending && !task.streamProblem && (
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
          {task.canClearReceipt && (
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
                {task.canLookup && <Button onClick={task.lookup}>再次查找</Button>}
                {task.canRetry && <Button onClick={() => void task.retry()}>重试原提交</Button>}
                <Button onClick={task.clear}>清除本页回执</Button>
              </div>
            </>
          )}
          {!id && task.task && !task.pending && (
            <div className="inline-controls">
              {visibleId && <Button onClick={openNativeConversation}>打开原生会话</Button>}
              <AddButton label="新建对话" onClick={task.clear} />
            </div>
          )}
          {!pending && lastTurn === 'interrupted' && (
            <Feedback tone="warning" title="上一轮已中断，未生成完整回复" />
          )}
          {!pending && lastTurn === 'failed' && <Feedback tone="warning" title="上一轮生成失败" />}
          {legacyError && <Feedback tone="error" title={legacyError} />}
          <ProjectChatComposer
            stopDisabled={stopDisabled}
            onSend={(text) => runtime.thread.append(text)}
          />
        </ThreadPrimitive.Root>
      </AssistantRuntimeProvider>
    </div>
  );
}

export default function ProjectConversationPage() {
  const { conversationId } = useParams();
  const drafts = useRef(new Map<string, string>());
  const connection = useQuery({ ...agentConnection, refetchOnWindowFocus: 'always' });
  if (connection.isPending) return <Loading />;
  if (connection.isError && !connection.data?.harness)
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
      drafts={drafts}
      connectionFailure={
        connection.isError ? (
          <Failure
            error={connection.error}
            onRetry={() => void connection.refetch()}
            retrying={connection.isFetching}
          />
        ) : null
      }
      id={conversationId}
      taskScope={taskScope}
      taskSubmissionEnabled={connection.data.task_submission_enabled ?? false}
    />
  );
}
