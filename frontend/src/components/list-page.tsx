import type { ReactNode } from 'react';

import { Breadcrumbs } from '@/components/page-breadcrumbs';
import styles from './list-page.module.css';

export function ListPage({
  title,
  search,
  actions,
  actionsLabel,
  children,
}: {
  title: string;
  search?: ReactNode;
  actions?: ReactNode;
  actionsLabel?: string;
  children: ReactNode;
}) {
  return (
    <div className="content-stack">
      <header className={`page-toolbar ${styles.toolbar}`}>
        <h1 className="sr-only">{title}</h1>
        <Breadcrumbs current={title} />
        {(search || actions) && (
          <div className={styles.controls}>
            {search && <search className={styles.search}>{search}</search>}
            {actions && (
              <div
                className={`inline-controls ${styles.actions}`}
                role={actionsLabel ? 'group' : undefined}
                aria-label={actionsLabel}
              >
                {actions}
              </div>
            )}
          </div>
        )}
      </header>
      {children}
    </div>
  );
}
