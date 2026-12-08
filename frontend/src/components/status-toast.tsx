import { IconInfoCircle, IconTickCircle } from '@douyinfe/semi-icons';
import { useSyncExternalStore } from 'react';

import { statusToastStore } from '@/lib/status-toast';
import styles from './status-toast.module.css';

export function StatusToastRegion() {
  const { subscribe, getSnapshot, pause, resume } = statusToastStore;
  const items = useSyncExternalStore(subscribe, getSnapshot);

  return (
    <div className={styles.region} role="status" aria-atomic="false" aria-relevant="additions">
      {items.map((item) => {
        const Icon = item.tone === 'success' ? IconTickCircle : IconInfoCircle;
        return (
          <div
            key={item.id}
            className={styles.toast}
            onMouseEnter={() => pause(item.id)}
            onMouseLeave={() => resume(item.id)}
          >
            <Icon size="large" className={styles.icon} data-tone={item.tone} aria-hidden />
            <span className={styles.message}>{item.message}</span>
          </div>
        );
      })}
    </div>
  );
}
