import cards from '../cards.module.css';
import { Button, Tag } from '@douyinfe/semi-ui';
import { useMutation } from '@tanstack/react-query';
import { IconActivity } from '@douyinfe/semi-icons';
import { useId } from 'react';

import { generateForecast } from '@/api/research';
import type { ResearchSnapshot, TrendForecast as Forecast } from '@/api/types';
import { Section } from '@/components/content-section';
import { Feedback } from '@/components/feedback-message';
import { Failure } from '@/components/query-state';
import { formatSignedPercent } from '@/lib/format';

import { directionToneClass, forecastDirectionLabels } from '../format';
import badgeStyles from '../trend-badge.module.css';
import styles from './trend-forecast.module.css';

function RangeIndicator({
  low,
  high,
  projected,
  tone,
}: {
  low: number;
  high: number;
  projected: number;
  tone: 'up' | 'down' | 'flat';
}) {
  const bound = Math.max(Math.abs(low), Math.abs(high), Math.abs(projected), 1);
  const toPercent = (value: number) =>
    Math.max(0, Math.min(100, ((value + bound) / (2 * bound)) * 100));
  const left = toPercent(Math.min(low, high));
  const right = toPercent(Math.max(low, high));
  const point = toPercent(projected);
  return (
    <div className={styles.rangeTrack} aria-hidden>
      <span className={styles.rangeZero} style={{ left: '50%' }} />
      <span
        className={styles.rangeFill}
        style={{ left: `${left}%`, width: `${Math.max(2, right - left)}%` }}
      />
      <span className={styles.rangeMarker} data-tone={tone} style={{ left: `${point}%` }} />
    </div>
  );
}

export function TrendForecast({
  symbol,
  revision,
  method,
  canPredict,
  onShowMaterials,
}: {
  symbol: string;
  revision: string;
  method: ResearchSnapshot['forecast_method'];
  canPredict: boolean;
  onShowMaterials: () => void;
}) {
  const methodId = useId();
  const forecast = useMutation<Forecast>({
    mutationFn: () => generateForecast(symbol, revision),
  });
  const result = forecast.data;
  return (
    <Section
      title="未来趋势预测"
      aria-label="未来趋势预测"
      surface="card"
      actions={
        <div className="inline-controls">
          <span id={methodId} className="meta">
            {method.name} · {method.version}
          </span>
          <Button
            theme="solid"
            icon={<IconActivity aria-hidden />}
            aria-label={result ? '重新预测' : '生成趋势预测'}
            aria-describedby={methodId}
            aria-busy={forecast.isPending}
            disabled={!canPredict || forecast.isPending}
            onClick={() => forecast.mutate()}
          >
            {forecast.isPending ? '正在计算…' : result ? '重新预测' : '生成趋势预测'}
          </Button>
        </div>
      }
    >
      <p className="secondary-text">最近60个已收盘交易日的价格趋势外推，手动生成后查看结果。</p>
      {!canPredict && (
        <Feedback tone="warning" title="请先核对本地行情的数据条件">
          <Button theme="borderless" onClick={onShowMaterials}>
            查看行情资料
          </Button>
        </Feedback>
      )}
      {forecast.isPending && <p role="status">正在基于本地行情计算趋势预测…</p>}
      {forecast.error && <Failure error={forecast.error} />}
      {result && (
        <>
          <p role="status" className="meta">
            {result.status === 'ready' ? '预测已生成' : '数据条件未满足'} · 行情截至{' '}
            {result.data_as_of ?? '无'} · {result.source ?? '来源未确认'} · 前复权
          </p>
          {!!result.warnings.length && (
            <Feedback tone="warning" title={result.warnings.join('；')} />
          )}
          <div className="card-grid">
            {result.horizons.map((item) => {
              const tone = item.direction;
              const valueTone = directionToneClass(tone);
              const hasRange = item.reference_low_pct != null && item.reference_high_pct != null;
              return (
                <article
                  key={item.horizon_days}
                  aria-label={`未来${item.horizon_days}个交易日预测`}
                  className={`${cards.forecastCard} ${styles.card}`}
                  data-tone={tone}
                >
                  <div className="section-heading">
                    <h3 className={styles.title}>未来 {item.horizon_days} 个交易日</h3>
                    <span className={badgeStyles.badge} data-tone={tone}>
                      {forecastDirectionLabels[tone]}
                    </span>
                  </div>
                  <div className={styles.metricBlock}>
                    <p className={`${styles.value} ${valueTone}`}>
                      {formatSignedPercent(item.projected_return_pct)}
                    </p>
                    <p className="meta">预期涨跌幅</p>
                  </div>
                  <dl className={`small-text ${styles.rangeBlock}`}>
                    <dt>历史误差参考范围</dt>
                    <dd>
                      {!hasRange
                        ? '历史样本不足'
                        : `${formatSignedPercent(item.reference_low_pct!)} ～ ${formatSignedPercent(item.reference_high_pct!)}`}
                    </dd>
                    {hasRange && (
                      <RangeIndicator
                        low={item.reference_low_pct!}
                        high={item.reference_high_pct!}
                        projected={item.projected_return_pct}
                        tone={tone}
                      />
                    )}
                  </dl>
                  <p className="meta">
                    {item.calibration_count} 个误差样本 · {item.validation_count} 次历史检验
                  </p>
                  {item.mae_pct == null || item.baseline_mae_pct == null ? (
                    <p className="meta">历史检验样本不足，暂不评价预测误差。</p>
                  ) : (
                    <div className={`meta ${styles.forecastError}`}>
                      <p>
                        历史平均误差 {item.mae_pct.toFixed(2)} 个百分点 · 不变价基线{' '}
                        {item.baseline_mae_pct.toFixed(2)} 个百分点
                      </p>
                      <Tag color={item.improves_baseline ? 'green' : 'orange'}>
                        {item.improves_baseline ? '历史误差低于基线' : '历史误差未优于基线'}
                      </Tag>
                    </div>
                  )}
                </article>
              );
            })}
          </div>
          <details className="disclosure meta">
            <summary>方法与局限</summary>
            <div className="content-stack">
              <p>
                {result.method_version} · {result.bar_count} 条本地日线 · 最近 {result.fit_window}{' '}
                日拟合
              </p>
              {result.limitations.map((text) => (
                <p key={text} className="note-paragraph">
                  {text}
                </p>
              ))}
              <p className="note-paragraph">
                资料版本 {result.source_revision.slice(0, 12)}
                ；更新行情、策略参数或观察列表后，请重新生成。
              </p>
            </div>
          </details>
        </>
      )}
      <p className="meta">趋势外推不保证后续走势。参考范围不是未来覆盖率或上涨概率。</p>
    </Section>
  );
}
