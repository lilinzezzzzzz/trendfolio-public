import { Button, Select } from '@douyinfe/semi-ui';
import { IconCopy, IconDownload } from '@douyinfe/semi-icons';
import { Link } from 'react-router-dom';
import type { StrategyDetail } from '@/api/types';
import { strategyExport } from './strategy-export';
import styles from './strategy-detail-page.module.css';

interface Props {
  saved: StrategyDetail | undefined;
  view: StrategyDetail | undefined;
  history: number | null;
  dirty: boolean;
  content: string | undefined;
  listSearch: string;
  pending: boolean;
  onVersion: (revision: number | null) => void;
  onRestore: () => void;
}

export function StrategyVersionActions({
  saved,
  view,
  history,
  dirty,
  content,
  listSearch,
  pending,
  onVersion,
  onRestore,
}: Props) {
  const download = strategyExport({ saved, history, dirty, content });
  if (!saved && !download) return null;
  return (
    <div className="inline-controls">
      {saved && saved.revision > 1 && (
        <>
          <span id="strategy-version-label" className="sr-only">
            查看版本
          </span>
          <Select
            aria-labelledby="strategy-version-label"
            className={styles.revisionSelect}
            disabled={pending}
            value={history ?? 0}
            optionList={[
              { value: 0, label: `当前 v${saved.revision}`, showTick: false },
              ...Array.from({ length: saved.revision - 1 }, (_, index) => {
                const revision = saved.revision - index - 1;
                return { value: revision, label: `v${revision}`, showTick: false };
              }),
            ]}
            // onChange 要等下拉框关闭，期间复制或导出会使用上一个版本。
            onSelect={(value) => onVersion(typeof value === 'number' && value > 0 ? value : null)}
          />
        </>
      )}
      {view && (
        <Link to="/strategy/new" state={{ copy: view, listSearch }} className="action-link">
          <IconCopy aria-hidden />
          复制为新策略
        </Link>
      )}
      {download && (
        <a className="action-link" {...download}>
          <IconDownload aria-hidden />
          导出 Markdown
        </a>
      )}
      {saved?.archived && history === null && (
        <Button disabled={pending} onClick={onRestore}>
          恢复策略
        </Button>
      )}
    </div>
  );
}
