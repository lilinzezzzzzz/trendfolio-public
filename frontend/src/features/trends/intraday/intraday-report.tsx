import type { IntradayReport } from '@/api/intraday';
import { marketTimestamp } from '@/lib/format';

import { TradingActivity } from './intraday-activity';
import { VolumeWindows } from './intraday-windows';
import { TrendOverview } from './intraday-trend';
import styles from './intraday.module.css';

export function Metrics({ report }: { report: IntradayReport }) {
  return (
    <div className="content-stack">
      <div className={styles.heading}>
        <h3>
          {report.symbol} · {report.trade_date} 截至 {report.cutoff}
        </h3>
        <span className="meta">
          {report.evidence_mode} · {marketTimestamp(report.generated_at)} 生成
        </span>
      </div>
      {report.gaps.length > 0 && <p role="status">部分数据待核实 · {report.gaps.join('；')}</p>}
      {report.trend ? (
        <TrendOverview key={report.request_id} trend={report.trend} />
      ) : (
        <p className="meta">旧版归档未记录日内路径和推动能力，可获取同窗指标生成新版报告。</p>
      )}
      <VolumeWindows windows={report.windows} />
      <TradingActivity report={report} />
      <details className={styles.details}>
        <summary>来源和证据版本</summary>
        <p>
          未复权分钟 · {report.source}。历史分价按通达信各价位成交份数跨日合并。量能分层为试行阈值。
        </p>
        <p>主证据 {report.request_id}</p>
        <p>上下文 {report.context_version}</p>
      </details>
    </div>
  );
}
