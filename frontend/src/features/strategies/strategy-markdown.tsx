import { Tabs, TabPane, TextArea } from '@douyinfe/semi-ui';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import markdownStyles from '@/components/markdown/markdown.module.css';
import { MarkdownImage, MarkdownTable } from '@/components/markdown/markdown-elements';
import styles from './strategy-detail-page.module.css';

export function StrategyMarkdown({ content, title }: { content: string; title?: string }) {
  return (
    <article className={`${markdownStyles.markdown} ${styles.markdown}`}>
      <Markdown
        skipHtml
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ node, children }) =>
            node?.position?.start.offset === 0 && children === title ? null : <h2>{children}</h2>,
          img: MarkdownImage,
          table: ({ children }) => <MarkdownTable label="策略表格">{children}</MarkdownTable>,
        }}
      >
        {content}
      </Markdown>
    </article>
  );
}

export function MarkdownEditor({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  const input = (label: string) => (
    <TextArea
      aria-label={label}
      className={styles.editorInput}
      required
      maxLength={65536}
      value={value}
      onChange={onChange}
    />
  );
  const preview = (empty: string) => (
    <div className={styles.preview}>
      {value.trim() ? (
        <StrategyMarkdown content={value} />
      ) : (
        <p className="secondary-text">{empty}</p>
      )}
    </div>
  );
  return (
    <Tabs
      defaultActiveKey="edit"
      keepDOM={false}
      preventScroll
      className={`${styles.editorTabs} content-tabs`}
    >
      <TabPane itemKey="edit" tab="编辑正文">
        {input('Markdown 正文')}
      </TabPane>
      <TabPane itemKey="preview" tab="预览">
        {preview('输入 Markdown 后可预览正文。')}
      </TabPane>
      <TabPane itemKey="split" tab="双栏对照">
        <div className={styles.splitGrid}>
          {input('Markdown 正文（分栏）')}
          {preview('输入 Markdown 后可实时预览正文。')}
        </div>
      </TabPane>
    </Tabs>
  );
}
