import { Tag } from '@douyinfe/semi-ui';
import { SESSION_LABELS, toneToTagColor } from './format';
import type { ReportTone, VolumePriceReportData } from '../../../contracts/volume-price/schema';
import styles from './volume-price-report.module.css';

function metricToneClass(tone?: ReportTone): string | undefined {
  if (tone === 'up') return 'tone-up';
  if (tone === 'down') return 'tone-down';
  return undefined;
}

export function ReportHeader({ data }: { data: VolumePriceReportData }) {
  const sessionLabel = SESSION_LABELS[data.session] ?? data.session;
  const highlights = data.highlights ?? [];
  return (
    <header className={styles.header}>
      <div className={styles.wrap}>
        <div className={styles.headerTop}>
          <div className={styles.titleGroup}>
            <h1>{`${data.symbol} ${data.name}`}</h1>
            <Tag color="blue" type="light">
              {sessionLabel}
            </Tag>
            {data.evidenceMode && (
              <Tag color="grey" type="light">
                {data.evidenceMode}
              </Tag>
            )}
          </div>
          {data.strategy && <span className="meta">{data.strategy}</span>}
        </div>
        <div className={styles.metaRow}>
          <span>{`交易日 ${data.tradeDate}`}</span>
          {data.window && <span>{`观察区间 ${data.window}`}</span>}
          <span>{`行情截至 ${data.cutoff}`}</span>
          {data.status && <span>{data.status}</span>}
        </div>
        {(data.summary || highlights.length > 0) && (
          <div className={styles.summaryBox}>
            {data.summary && <p className={styles.summaryLead}>{data.summary}</p>}
            {highlights.length > 0 && (
              <ul className={styles.highlightList}>
                {highlights.map((entry, idx) => {
                  if (typeof entry === 'string') return <li key={idx}>{entry}</li>;
                  return (
                    <li key={idx}>
                      {entry.label && (
                        <>
                          <Tag size="small" color={toneToTagColor(entry.tone)} type="light">
                            {entry.label}
                          </Tag>{' '}
                        </>
                      )}
                      {entry.text}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}
      </div>
    </header>
  );
}

export function MetricCards({ metrics = [] }: Pick<VolumePriceReportData, 'metrics'>) {
  if (!metrics.length) return null;
  return (
    <section aria-label="核心指标" className={styles.metricGrid}>
      {metrics.map((metric, idx) => (
        <article key={idx} className={styles.metricCard}>
          <div className={styles.metricHeader}>
            <span className={styles.metricLabel}>{metric.label}</span>
            {metric.tone && (
              <Tag size="small" color={toneToTagColor(metric.tone)} type="light">
                {metric.tone === 'up'
                  ? '偏强'
                  : metric.tone === 'down'
                    ? '偏弱'
                    : metric.tone === 'caution'
                      ? '提示'
                      : '关键'}
              </Tag>
            )}
          </div>
          <p className={`${styles.metricValue} ${metricToneClass(metric.tone) ?? ''}`}>
            {metric.value}
          </p>
          {metric.detail && <p className={styles.metricDetail}>{metric.detail}</p>}
        </article>
      ))}
    </section>
  );
}
