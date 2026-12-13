import { Button, Tag } from '@douyinfe/semi-ui';
import { useQuery } from '@tanstack/react-query';

import { researchQueries } from '@/api/research';
import { Feedback } from '@/components/feedback-message';
import { Failure, Loading, EmptyState } from '@/components/query-state';
import { RefreshButton } from '@/components/refresh-button';
import { hasTargetResearchReceipt } from '@/features/chat/use-project-agent-task';
import { Intraday } from '@/features/trends/components/intraday';
import { MarketEvidence } from '@/features/trends/components/market-evidence';
import { TargetResearch } from '@/features/trends/components/target-research';
import { TrendForecast } from '@/features/trends/components/trend-forecast';
import { direction, marketTimestamp } from '@/lib/format';

import badgeStyles from './trend-badge.module.css';
import styles from './trend-detail.module.css';

function stateTone(state: string): 'up' | 'down' | 'flat' {
  if (state === 'uptrend') return 'up';
  if (state === 'downtrend') return 'down';
  return 'flat';
}

function directionToneClass(value: string): string {
  if (value === 'up') return 'tone-up';
  if (value === 'down') return 'tone-down';
  return 'tone-flat';
}

export default function TrendDetail({
  symbol,
  onShowMaterials,
}: {
  symbol: string;
  onShowMaterials: () => void;
}) {
  const research = useQuery(researchQueries.snapshot(symbol));
  const snapshot = research.data;
  const refreshResearch = () => void research.refetch();
  if (research.isPending) return <Loading />;
  if (research.error)
    return (
      <Failure
        error={research.error}
        onRetry={refreshResearch}
        retrying={research.isFetching}
        retryLabel="重试读取趋势"
      />
    );
  if (!snapshot) return <EmptyState>暂无研究数据</EmptyState>;
  const trend = snapshot.trend;
  const status = trend.market_status;
  const agentEnabled = snapshot.agent_target_research_enabled;

  const latestBar = snapshot.bars.at(-1);
  const previousBar = snapshot.bars.at(-2);
  const latestClose = latestBar ? Number(latestBar.close) : null;
  const previousClose = previousBar ? Number(previousBar.close) : null;
  const dailyChangePct =
    latestClose != null &&
    previousClose != null &&
    previousClose > 0 &&
    Number.isFinite(latestClose) &&
    Number.isFinite(previousClose)
      ? ((latestClose - previousClose) / previousClose) * 100
      : null;
  const dailyTone =
    dailyChangePct == null || dailyChangePct === 0
      ? 'tone-flat'
      : dailyChangePct > 0
        ? 'tone-up'
        : 'tone-down';

  const localForecast = (
    <TrendForecast
      key={`${symbol}:${snapshot.revision}`}
      symbol={symbol}
      revision={snapshot.revision}
      method={snapshot.forecast_method}
      canPredict={trend.is_current_verified}
      onShowMaterials={onShowMaterials}
    />
  );
  const agentResearch = (agentEnabled || hasTargetResearchReceipt(symbol)) && (
    <TargetResearch symbol={symbol} enabled={agentEnabled} onShowMaterials={onShowMaterials} />
  );
  return (
    <div className="page-stack">
      <section aria-label="当前趋势状态" className="content-stack surface-card">
        <div className={styles.heroHeader}>
          <div className="inline-controls">
            <h2>当前趋势状态</h2>
            <span className={badgeStyles.badge} data-tone={stateTone(trend.state)}>
              {trend.state_label}
            </span>
          </div>
          <Tag color={status.status === 'ready' ? 'green' : 'orange'}>{status.label}</Tag>
        </div>
        <div className={styles.kpiGrid}>
          <div className={styles.kpiTile}>
            <span className={styles.kpiLabel}>最新前复权收盘</span>
            <div className={styles.kpiValue}>
              <span>
                {latestClose != null && Number.isFinite(latestClose) ? latestClose.toFixed(4) : '—'}
              </span>
              {dailyChangePct != null && (
                <span className={`${styles.kpiDelta} ${dailyTone}`}>
                  {dailyChangePct > 0 ? '+' : ''}
                  {dailyChangePct.toFixed(2)}%
                </span>
              )}
            </div>
            <span className={styles.kpiNote}>{latestBar?.trade_date ?? '暂无已收盘日线'}</span>
          </div>
          <div className={styles.kpiTile}>
            <span className={styles.kpiLabel}>短期趋势</span>
            <div className={`${styles.kpiValue} ${directionToneClass(trend.short_trend)}`}>
              {direction(trend.short_trend)}
            </div>
            <span className={styles.kpiNote}>
              基于 MA{trend.strategy_parameters.fast_ma_window} 短期节奏
            </span>
          </div>
          <div className={styles.kpiTile}>
            <span className={styles.kpiLabel}>中期趋势</span>
            <div className={`${styles.kpiValue} ${directionToneClass(trend.medium_trend)}`}>
              {direction(trend.medium_trend)}
            </div>
            <span className={styles.kpiNote}>
              基于 MA{trend.strategy_parameters.slow_ma_window} 中期方向
            </span>
          </div>
          <div className={styles.kpiTile}>
            <span className={styles.kpiLabel}>连续确认</span>
            <div className={styles.kpiValue}>
              {trend.confirmed ? `${trend.confirmation_closes} 日` : '未确认'}
            </div>
            <span className={styles.kpiNote}>
              {trend.confirmed
                ? `连续${trend.confirmation_closes}个收盘满足同一规则`
                : '未形成连续确认'}
            </span>
          </div>
        </div>
        {status.warnings.length > 0 && (
          <Feedback tone="warning" title="数据条件未满足：仅供查看历史形态">
            {status.warnings.join('；')}
          </Feedback>
        )}
        {status.collection.status === 'failed' && (
          <Feedback tone="error" title="最近一次日线采集未成功">
            当前展示本地留存数据。
            <Button theme="borderless" onClick={onShowMaterials}>
              查看行情资料
            </Button>
            <details>
              <summary>查看采集详情</summary>
              {status.collection.detail}
            </details>
          </Feedback>
        )}
      </section>
      {agentEnabled ? (
        <>
          {agentResearch}
          <details className="disclosure">
            <summary>本地趋势外推</summary>
            {localForecast}
          </details>
        </>
      ) : (
        <>
          {localForecast}
          {agentResearch}
        </>
      )}
      <MarketEvidence snapshot={snapshot} />
      <Intraday key={symbol} symbol={symbol} latest={latestBar?.trade_date} />
      <details className="disclosure">
        <summary>趋势依据与数据质量</summary>
        <div className="content-stack">
          <div className="form-actions">
            <RefreshButton
              label="刷新本地结果"
              busy={research.isFetching}
              disabled={research.isFetching}
              onClick={refreshResearch}
            />
          </div>
          <ul className="bullet-list">
            {trend.evidence.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
          <dl className="evidence-grid meta">
            <div>
              <dt>应覆盖收盘日</dt>
              <dd>{status.expected_session ?? '日历待核实'}</dd>
            </div>
            <div>
              <dt>最近采集尝试</dt>
              <dd>{marketTimestamp(status.collection.attempted_at)}</dd>
            </div>
            <div>
              <dt>采集记录</dt>
              <dd>
                {status.collection.status === 'success'
                  ? '最近日线采集成功'
                  : status.collection.status === 'failed'
                    ? '最近日线采集失败'
                    : '无对应日线采集记录'}
              </dd>
            </div>
            <div>
              <dt>有效日线</dt>
              <dd>
                {trend.bar_count} 个交易日 · 排除 {status.excluded_bar_count}{' '}
                条未收盘、未来或非交易日日线
              </dd>
            </div>
          </dl>
          {status.collection.status === 'unrecorded' && (
            <p className="meta">
              没有与当前日线对应的程序采集记录；手工导入的数据也可能出现此状态。
            </p>
          )}
          {trend.limitations.map((text) => (
            <p key={text} className="meta">
              {text}
            </p>
          ))}
        </div>
      </details>
    </div>
  );
}
