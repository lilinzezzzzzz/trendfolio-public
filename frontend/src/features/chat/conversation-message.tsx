import { MessagePrimitive, useAuiState } from '@assistant-ui/react';
import { MarkdownTextPrimitive } from '@assistant-ui/react-markdown';
import { useId } from 'react';
import remarkGfm from 'remark-gfm';

import markdownStyles from '@/components/markdown/markdown.module.css';
import { MarkdownImage, MarkdownTable } from '@/components/markdown/markdown-elements';
import styles from './chat-page.module.css';

function ConversationMarkdown() {
  const footnotePrefix = `chat-${useId()}-`;

  return (
    <MarkdownTextPrimitive
      className={`${markdownStyles.markdown} ${styles.markdown}`}
      skipHtml
      smooth={false}
      defer
      remarkPlugins={[remarkGfm]}
      remarkRehypeOptions={{ clobberPrefix: footnotePrefix }}
      components={{
        h1: ({ children }) => <h2>{children}</h2>,
        img: MarkdownImage,
        table: ({ children }) => <MarkdownTable label="消息表格">{children}</MarkdownTable>,
      }}
    />
  );
}

export function ConversationMessage() {
  const isUser = useAuiState((state) => state.message.role === 'user');

  return (
    <MessagePrimitive.Root className={`${styles.message} ${isUser ? styles.user : ''}`}>
      <strong className={styles.roleLabel}>{isUser ? '你' : 'Codex'}</strong>
      <MessagePrimitive.Parts components={{ Text: ConversationMarkdown }} />
    </MessagePrimitive.Root>
  );
}
