import { Button, TextArea } from '@douyinfe/semi-ui';
import { useRef, type RefObject } from 'react';

import styles from './chat-page.module.css';

export function ChatComposer({
  draft,
  pending,
  disabled,
  stopDisabled,
  onChange,
  onSend,
  onStop,
  formRef,
}: {
  draft: string;
  pending: boolean;
  disabled?: boolean;
  stopDisabled?: boolean;
  onChange: (draft: string) => void;
  onSend: () => void;
  onStop: () => void;
  formRef?: RefObject<HTMLFormElement | null>;
}) {
  const fallback = useRef<HTMLFormElement>(null);
  const composer = formRef ?? fallback;
  return (
    <form
      ref={composer}
      className="content-stack"
      onSubmit={(event) => {
        event.preventDefault();
        if (!pending && !disabled && draft.trim()) onSend();
      }}
    >
      <div className="field">
        <label htmlFor="codex-message">消息</label>
        <TextArea
          id="codex-message"
          placeholder="输入消息"
          rows={3}
          maxLength={8000}
          value={draft}
          onChange={onChange}
          readOnly={pending}
          onKeyDown={(event) => {
            if (event.key !== 'Enter' || event.shiftKey) return;
            if (event.nativeEvent.isComposing || event.keyCode === 229) return;
            event.preventDefault();
            composer.current?.requestSubmit();
          }}
        />
      </div>
      <div className={styles.actions}>
        <span className="meta">Enter 发送 · Shift+Enter 换行</span>
        {pending ? (
          <Button
            disabled={stopDisabled}
            onClick={(event) => {
              // 停止后这里会变为提交按钮，取消这次点击的默认表单行为。
              event.preventDefault();
              onStop();
            }}
          >
            停止
          </Button>
        ) : (
          <Button htmlType="submit" theme="solid" disabled={!draft.trim() || disabled}>
            发送
          </Button>
        )}
      </div>
    </form>
  );
}
