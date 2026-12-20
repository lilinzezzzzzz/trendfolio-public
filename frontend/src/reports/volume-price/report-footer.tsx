import type { VolumePriceReportData } from '../../../contracts/volume-price/schema';
import styles from './volume-price-report.module.css';

export function ReportFooter({ data }: { data: VolumePriceReportData }) {
  const snapshot = data.session === 'close' && data.evidenceSnapshot;
  const evidenceDir = snapshot && /^[a-f0-9]{64}$/.test(snapshot) ? `./evidence/${snapshot}` : null;
  const safeSources = (data.sources ?? []).filter((source) => source.url.startsWith('https://'));
  return (
    <footer className={`${styles.wrap} ${styles.footer}`}>
      <p>
        {[
          data.generatedAt && `生成于 ${data.generatedAt}`,
          data.contextVersion && `依据版本 ${data.contextVersion}`,
        ]
          .filter(Boolean)
          .join(' · ')}
      </p>
      <ul className={styles.sourceList}>
        {data.evidenceMatched !== false && (data.session !== 'close' || evidenceDir) && (
          <li>
            <a href={`${evidenceDir ?? '.'}/evidence.json`}>本次留档证据</a>
          </li>
        )}
        {data.evidenceMatched && evidenceDir && data.hasSupplementalSnapshot && (
          <li>
            <a href={`${evidenceDir}/supplemental-evidence.json`}>补充附件</a>
          </li>
        )}
        {safeSources.map((source, idx) => (
          <li key={idx}>
            <a href={source.url} target="_blank" rel="noreferrer">
              {source.label}
            </a>
          </li>
        ))}
      </ul>
    </footer>
  );
}
