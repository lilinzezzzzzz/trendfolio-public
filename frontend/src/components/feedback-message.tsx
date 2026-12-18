import styles from './feedback-message.module.css';
import type { ReactNode } from 'react';
import { IconInfoCircle, IconTickCircle } from '@douyinfe/semi-icons';
import { Banner } from '@douyinfe/semi-ui';

export function Feedback({
  title,
  children,
  tone = 'info',
}: {
  title: ReactNode;
  children?: ReactNode;
  tone?: 'info' | 'success' | 'warning' | 'error';
}) {
  if (tone === 'error' || tone === 'warning') {
    return (
      <Banner
        type={tone === 'error' ? 'danger' : tone}
        title={title}
        description={children}
        fullMode={false}
        closeIcon={null}
        className={styles.banner}
      />
    );
  }
  const Icon = tone === 'success' ? IconTickCircle : IconInfoCircle;
  return (
    <div role="status" className={styles.status} data-tone={tone}>
      <Icon aria-hidden />
      <div>
        <strong>{title}</strong>
        {children && <div>{children}</div>}
      </div>
    </div>
  );
}
