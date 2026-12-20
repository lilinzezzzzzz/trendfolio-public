import type { ReactNode } from 'react';

import styles from './markdown.module.css';

// 只展示替代文本，不按消息或文档里的地址加载图片。
export function MarkdownImage({ alt }: { alt?: string }) {
  return <span>{alt}</span>;
}

export function MarkdownTable({ label, children }: { label: string; children?: ReactNode }) {
  return (
    <div className={styles.table} role="region" aria-label={label} tabIndex={0}>
      <table>{children}</table>
    </div>
  );
}
