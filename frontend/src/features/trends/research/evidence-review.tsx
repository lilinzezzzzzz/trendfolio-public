import cards from '../cards.module.css';
import type { TargetResearchEvidence } from '@/api/target-research';
import { marketTimestamp } from '@/lib/format';
import styles from './target-research.module.css';

export function EvidenceReview({ evidence }: { evidence: TargetResearchEvidence }) {
  const lastBar = evidence.qfq.at(-1);
  return (
    <div className="content-stack">
      <h3>冻结资料</h3>
      <dl className={`card-grid meta ${cards.evidenceGrid}`}>
        <div>
          <dt>前复权日线截止</dt>
          <dd>
            {marketTimestamp(evidence.evidence_cutoff)} · {evidence.qfq.length} 个交易日
          </dd>
        </div>
        <div>
          <dt>日线来源与采集时间</dt>
          <dd>
            {lastBar?.source ?? '暂无'} · {marketTimestamp(lastBar?.fetched_at)}
          </dd>
        </div>
        <div>
          <dt>交易日历</dt>
          <dd>{evidence.calendar_source ?? '待核实'}</dd>
        </div>
        <div>
          <dt>预测交易日</dt>
          <dd>{evidence.forecast_sessions.join('、') || '待核实'}</dd>
        </div>
        <div>
          <dt>研究框架与日线策略</dt>
          <dd>
            {evidence.framework_version} · 日线修订 {evidence.strategy_revision}
          </dd>
        </div>
      </dl>
      {!!evidence.gaps.length && (
        <ul className="bullet-list">
          {evidence.gaps.map((gap) => (
            <li key={gap.reason}>
              {gap.blocking ? '需补齐后提交' : '待核实'} · {gap.reason}
            </li>
          ))}
        </ul>
      )}
      <details className="disclosure">
        <summary>查看证据明细与版本</summary>
        <pre className={styles.evidence}>{JSON.stringify(evidence, null, 2)}</pre>
      </details>
    </div>
  );
}
