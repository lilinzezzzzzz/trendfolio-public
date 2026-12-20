import cards from '../cards.module.css';
import type { TargetResearchEvidence } from '@/api/target-research';
import { marketTimestamp } from '@/lib/format';
import styles from './target-research.module.css';

function HithinkEvidence({ summary }: { summary: NonNullable<TargetResearchEvidence['hithink']> }) {
  const { prices_match: match, compared_prices: count, window } = summary;
  let comparison = '未核验';
  if (match != null) {
    if (count === 0) comparison = '无共同样本，无法核验';
    else comparison = match ? '一致' : '价格或交易日期不一致';
  }
  return (
    <section aria-label="同花顺补充证据">
      <h4>补充来源 · 同花顺</h4>
      <dl className={`card-grid meta ${cards.evidenceGrid}`}>
        <div>
          <dt>净值适用日</dt>
          <dd>{summary.nav_date ?? '未记录'}</dd>
        </div>
        <div>
          <dt>单位净值 / 复权净值</dt>
          <dd>
            {summary.unit_nav ?? '未记录'} / {summary.adj_nav ?? '未记录'}
          </dd>
        </div>
        <div>
          <dt>前复权日线交叉验证</dt>
          <dd>
            {comparison}
            {count > 0 && ` · 已比对 ${count} 个价格`}
          </dd>
        </div>
        <div>
          <dt>日线核验区间</dt>
          <dd>{window?.length ? window.join(' 至 ') : '未记录'}</dd>
        </div>
      </dl>
    </section>
  );
}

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
      {evidence.hithink && <HithinkEvidence summary={evidence.hithink} />}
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
