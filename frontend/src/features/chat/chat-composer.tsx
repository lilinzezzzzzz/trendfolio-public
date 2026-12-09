import { Button, TextArea } from '@douyinfe/semi-ui';
import { useRef, type RefObject } from 'react';

import styles from './chat-page.module.css';

export function ChatComposer({
  draft,
  pending,
  disabled,
  onChange,
  onSend,
  onStop,
  formRef,
}: {
  draft: string;
  pending: boolean;
  disabled?: boolean;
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
      className={`${styles.composerCard} ${styles.composerTextarea}`}
      onSubmit={(event) => {
        event.preventDefault();
        if (!pending && !disabled && draft.trim()) onSend();
      }}
    >
      <label htmlFor="codex-message" className="sr-only">
        消息
      </label>
      <TextArea
        id="codex-message"
        placeholder="输入消息…"
        autosize={{ minRows: 2, maxRows: 6 }}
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
      <div className={styles.actions}>
        <span className="meta">Enter 发送 · Shift+Enter 换行</span>
        {pending ? (
          <Button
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
