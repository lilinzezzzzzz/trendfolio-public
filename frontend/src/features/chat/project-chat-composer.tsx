import { ComposerPrimitive, useAuiState } from '@assistant-ui/react';
import { Button } from '@douyinfe/semi-ui';

import styles from './chat-page.module.css';

export function ProjectChatComposer({
  onSend,
  stopDisabled,
}: {
  onSend: (draft: string) => void;
  stopDisabled: boolean;
}) {
  const draft = useAuiState((state) => state.composer.text);
  const canSend = useAuiState((state) => state.composer.canSend);
  const isRunning = useAuiState((state) => state.thread.isRunning);

  return (
    <ComposerPrimitive.Root
      className="content-stack"
      onSubmit={(event) => {
        // 等 Codex 确认提交再清空草稿，失败或停止时仍可编辑。
        event.preventDefault();
        if (!isRunning && canSend) onSend(draft);
      }}
    >
      <div className="field">
        <label htmlFor="codex-message">消息</label>
        <ComposerPrimitive.Input
          id="codex-message"
          className={styles.composerInput}
          placeholder="输入消息"
          minRows={3}
          maxRows={3}
          maxLength={8000}
          readOnly={isRunning}
          cancelOnEscape={false}
        />
      </div>
      <div className={styles.actions}>
        <span className="meta">Enter 发送 · Shift+Enter 换行</span>
        {isRunning ? (
          <ComposerPrimitive.Cancel asChild disabled={stopDisabled}>
            <Button type="primary" htmlType="button">
              停止
            </Button>
          </ComposerPrimitive.Cancel>
        ) : (
          <Button htmlType="submit" theme="solid" disabled={!canSend}>
            发送
          </Button>
        )}
      </div>
    </ComposerPrimitive.Root>
  );
}
