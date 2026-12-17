import { useMemo } from 'react';
import { Banner, Tag } from '@douyinfe/semi-ui';

import { Section } from '@/components/content-section';
import { DataTable, type Column } from '@/components/data-table';
import { Chart } from '@/features/trends/components/chart';

import { buildReportChartOption } from './chart-option';
import {
  SESSION_LABELS,
  formatCnySigned,
  formatCnyUnsigned,
  formatPrice,
  formatShares,
  formatSignedPercent,
  formatThresholdLegend,
  isFiniteNumber,
  minuteStart,
  ratioLabelToTagColor,
  toneToTagColor,
  trendToTagColor,
} from './format';
import type {
  DailyCloseData,
  LeverageItem,
  ReportTone,
  VolumePriceReportData,
  WindowMetricItem,
} from './types';
import styles from './volume-price-report.module.css';

interface IndicatorRow {
  key: string;
  label: string;
  item: WindowMetricItem;
  /** 实际覆盖时间（分钟起始时刻–结束时刻），缺省时显示分钟线标签。 */
  interval?: string;
  /** 涨跌与振幅的基准说明。 */
  baseline?: string;
  /** 全天行附带的日涨跌（较昨收）。 */
  dailyClose?: DailyCloseData | null;
}

const SEGMENT_TITLES: Record<string, string> = {
  full_day: '全天',
  morning: '上午',
  afternoon: '午后',
};

function segmentInterval(item: WindowMetricItem): string | undefined {
  if (item.status !== 'ready' || !item.start_minute || !item.end_minute) return undefined;
  const start = minuteStart(item.start_minute);
  return start ? `${start}–${item.end_minute}` : undefined;
}

function segmentBaseline(key: string, item: WindowMetricItem): string | undefined {
  if (item.status !== 'ready' || !isFiniteNumber(item.p0)) return undefined;
  if (item.p0_type === 'window_open' && item.start_minute) {
    return `较 ${item.start_minute} 首分钟开盘 ${formatPrice(item.p0)}`;
  }
  if (item.p0_type === 'prior_close') {
    const prior = item.prior_minute ?? (key === 'afternoon' ? '11:30' : null);
    return prior
      ? `较 ${prior} 收价 ${formatPrice(item.p0)}`
      : `较前一分钟收价 ${formatPrice(item.p0)}`;
  }
  return `基准 ${formatPrice(item.p0)}`;
}

function formatDailyClose(daily: DailyCloseData): string {
  if (!isFiniteNumber(daily.return_pct)) return '日涨跌（较昨收）待核实';
  return `日涨跌 ${formatSignedPercent(daily.return_pct)}（昨收 ${formatPrice(
    daily.previous_close,
  )} → ${daily.close_minute ?? ''} 收盘 ${formatPrice(daily.close)}）`;
}

interface LeverageRow {
  key: string;
  name: string;
  item: LeverageItem;
}

function toneTextClass(value: number | null | undefined): string {
  if (!isFiniteNumber(value) || value === 0) return 'tone-flat';
  return value > 0 ? 'tone-up' : 'tone-down';
}

function metricToneClass(tone?: ReportTone): string | undefined {
  if (tone === 'up') return 'tone-up';
  if (tone === 'down') return 'tone-down';
  return undefined;
}

function renderRatioCell(
  label: string | null | undefined,
  ratio: number | null | undefined,
  subtext: string,
) {
  const displayLabel = label || '待核实';
  return (
    <div>
      <span className={styles.cellPrimary}>
        <Tag size="small" color={ratioLabelToTagColor(displayLabel)} type="light">
          {displayLabel}
        </Tag>
        {isFiniteNumber(ratio) && <span>{ratio.toFixed(2)}x</span>}
      </span>
      {subtext && <span className={styles.cellSub}>{subtext}</span>}
    </div>
  );
}

function buildIndicatorColumns(includeLocal: boolean): Column<IndicatorRow>[] {
  const columns: Column<IndicatorRow>[] = [
    {
      title: includeLocal ? '窗口' : '时段',
      rowHeader: true,
      cell: (row) => <span className="cell-nowrap">{row.label}</span>,
    },
    {
      title: '区间',
      cell: ({ item, interval }) => {
        if (interval) {
          return (
            <div>
              <span className="cell-nowrap">{interval}</span>
              <span className={styles.cellSub}>连续竞价</span>
            </div>
          );
        }
        return item.status === 'ready' && item.start_minute && item.end_minute ? (
          <span className="cell-nowrap">{`${item.start_minute}–${item.end_minute}`}</span>
        ) : (
          <span className="secondary-text">—</span>
        );
      },
    },
    {
      title: '价格趋势 / 形态',
      cell: ({ item, baseline, dailyClose }) => {
        if (item.status !== 'ready') {
          return (
            <span className={styles.cellNote}>
              <Tag size="small" color="grey" type="light">
                暂不可用
              </Tag>{' '}
              {item.reason || '当前半场分钟数不足。'}
            </span>
          );
        }
        const shapeParts: string[] = [];
        if (isFiniteNumber(item.range_pct)) shapeParts.push(`振 ${item.range_pct.toFixed(2)}%`);
        if (isFiniteNumber(item.close_position_pct)) {
          shapeParts.push(`收位 ${item.close_position_pct.toFixed(2)}%`);
        }
        if (isFiniteNumber(item.pullback_ratio_pct)) {
          shapeParts.push(`回吐 ${item.pullback_ratio_pct.toFixed(2)}%`);
        }
        if (isFiniteNumber(item.lower_shadow_ratio_pct)) {
          shapeParts.push(`下影 ${item.lower_shadow_ratio_pct.toFixed(2)}%`);
        }
        if (includeLocal && isFiniteNumber(item.low_vs_local_low)) {
          const sign = item.low_vs_local_low > 0 ? '+' : '';
          shapeParts.push(`低点差 ${sign}${item.low_vs_local_low.toFixed(3)}`);
        }
        return (
          <div>
            <span className={styles.cellPrimary}>
              {item.trend && (
                <Tag size="small" color={trendToTagColor(item.trend)} type="light">
                  {item.trend}
                </Tag>
              )}
              <span className={toneTextClass(item.return_pct)}>
                {formatSignedPercent(item.return_pct)}
              </span>
            </span>
            {baseline && <span className={styles.cellSub}>{baseline}</span>}
            {shapeParts.length > 0 && (
              <span className={styles.cellSub}>{shapeParts.join(' · ')}</span>
            )}
            {dailyClose && <span className={styles.cellSub}>{formatDailyClose(dailyClose)}</span>}
          </div>
        );
      },
    },
    {
      title: '成交量 / 均价',
      cell: ({ item }) => {
        if (item.status !== 'ready') return <span className="secondary-text">—</span>;
        return (
          <div>
            <span className={styles.cellPrimary}>{formatShares(item.volume_shares)}</span>
            {isFiniteNumber(item.vwap) && (
              <span className={styles.cellSub}>{`均价 ${item.vwap.toFixed(3)} 元`}</span>
            )}
          </div>
        );
      },
    },
  ];

  if (includeLocal) {
    columns.push({
      title: '环比前窗',
      cell: ({ item }) => {
        if (item.status !== 'ready') return <span className="secondary-text">—</span>;
        const sub = item.local_window
          ? `前窗 ${item.local_window.replace('-', '–')}`
          : item.local_reason || '';
        return renderRatioCell(item.local_label, item.local_ratio, sub);
      },
    });
  }

  columns.push(
    {
      title: '较昨日同窗',
      cell: ({ item }) => {
        if (item.status !== 'ready') return <span className="secondary-text">—</span>;
        const sub =
          isFiniteNumber(item.previous_session_ratio) && item.previous_session
            ? `较 ${item.previous_session.slice(5)} 同窗`
            : item.previous_session_reason || '';
        return renderRatioCell(item.previous_session_label, item.previous_session_ratio, sub);
      },
    },
    {
      title: '买盘 / 卖盘（TDX）',
      cell: ({ item }) => {
        if (item.status !== 'ready') return <span className="secondary-text">—</span>;
        const tdx = item.tdx_ticks;
        const buyAmt = tdx?.buy?.amount_cny;
        const sellAmt = tdx?.sell?.amount_cny;
        const buyRatio = tdx?.buy_ratio_pct;
        if (!isFiniteNumber(buyAmt) || !isFiniteNumber(sellAmt)) {
          return (
            <Tag size="small" color="grey" type="light">
              待补充
            </Tag>
          );
        }
        const sideTone =
          isFiniteNumber(buyRatio) && buyRatio !== 50
            ? buyRatio > 50
              ? 'tone-up'
              : 'tone-down'
            : 'tone-flat';
        return (
          <div>
            <span className={`${styles.cellPrimary} ${sideTone}`}>
              {isFiniteNumber(buyRatio) ? `买占 ${buyRatio.toFixed(0)}%` : '买卖盘'}
            </span>
            <span className={styles.cellSub}>
              {`买 ${formatCnyUnsigned(buyAmt)} / 卖 ${formatCnyUnsigned(sellAmt)}`}
            </span>
          </div>
        );
      },
    },
    {
      title: '资金流（净额）',
      cell: ({ item }) => {
        if (item.status !== 'ready') return <span className="secondary-text">—</span>;
        const mainCny =
          item.order_flow?.status === 'ready' ? item.order_flow.main_cny : item.order_flow_main_cny;
        const superCny =
          item.order_flow?.status === 'ready'
            ? item.order_flow.super_cny
            : item.order_flow_super_cny;
        const smallCny =
          item.order_flow?.status === 'ready'
            ? item.order_flow.small_cny
            : item.order_flow_small_cny;
        const tdxNet = isFiniteNumber(item.tdx_ticks?.net_amount_cny)
          ? item.tdx_ticks?.net_amount_cny
          : item.tdx_net_amount_cny;
        if (isFiniteNumber(mainCny)) {
          const subParts: string[] = [];
          if (isFiniteNumber(superCny)) subParts.push(`超大 ${formatCnySigned(superCny)}`);
          if (isFiniteNumber(smallCny)) subParts.push(`小单 ${formatCnySigned(smallCny)}`);
          if (isFiniteNumber(tdxNet)) subParts.push(`TDX ${formatCnySigned(tdxNet)}`);
          return (
            <div>
              <span className={`${styles.cellPrimary} ${toneTextClass(mainCny)}`}>
                {`主力 ${formatCnySigned(mainCny)}`}
              </span>
              {subParts.length > 0 && (
                <span className={styles.cellSub}>{subParts.join(' · ')}</span>
              )}
            </div>
          );
        }
        if (isFiniteNumber(tdxNet)) {
          return (
            <span className={`${styles.cellPrimary} ${toneTextClass(tdxNet)}`}>
              {`TDX ${formatCnySigned(tdxNet)}`}
            </span>
          );
        }
        return (
          <Tag size="small" color="grey" type="light">
            待补充
          </Tag>
        );
      },
    },
    {
      title: '筹码分布（POC）',
      cell: ({ item }) => {
        if (item.status !== 'ready') return <span className="secondary-text">—</span>;
        const dist = item.tdx_ticks?.price_distribution;
        if (!dist || !isFiniteNumber(dist.poc_price)) {
          return (
            <Tag size="small" color="grey" type="light">
              待补充
            </Tag>
          );
        }
        return (
          <div>
            <span className={styles.cellPrimary}>{`POC ${dist.poc_price.toFixed(3)}`}</span>
            {isFiniteNumber(dist.value_area_low) && isFiniteNumber(dist.value_area_high) && (
              <span className={styles.cellSub}>
                {`密集 ${dist.value_area_low.toFixed(3)}–${dist.value_area_high.toFixed(3)}`}
              </span>
            )}
          </div>
        );
      },
    },
  );

  return columns;
}

const leverageColumns: Column<LeverageRow>[] = [
  {
    title: '项目',
    rowHeader: true,
    cell: (row) => <span className="cell-nowrap">{row.name}</span>,
  },
  {
    title: '状态 / 方向',
    cell: ({ item }) => {
      const label = item.judgment || '待核实';
      const color = item.judgment ? toneToTagColor(item.tone) : 'amber';
      return (
        <Tag size="small" color={color} type="light">
          {label}
        </Tag>
      );
    },
  },
  {
    title: '客观明细',
    cell: ({ item }) => <span className="break-text">{item.evidence || '待核实'}</span>,
  },
];

export function VolumePriceReportApp({ data }: { data: VolumePriceReportData }) {
  const recentColumns = useMemo(() => buildIndicatorColumns(true), []);
  const breakdownColumns = useMemo(() => buildIndicatorColumns(false), []);

  const recentRows = useMemo<IndicatorRow[]>(() => {
    const windows = data.recentWindows?.windows;
    if (!windows) return [];
    const titles: Record<string, string> = {
      '5m': '5 分钟',
      '15m': '15 分钟',
      '30m': '30 分钟',
      '60m': '60 分钟',
    };
    const ordered = ['5m', '15m', '30m', '60m'].filter((k) => k in windows);
    for (const key of Object.keys(windows)) {
      if (!ordered.includes(key)) ordered.push(key);
    }
    return ordered.map((key) => ({
      key,
      label: typeof titles[key] === 'string' ? titles[key] : key,
      item: windows[key] ?? {},
    }));
  }, [data.recentWindows]);

  const breakdownRows = useMemo<IndicatorRow[]>(() => {
    const breakdown = data.sessionBreakdown;
    const segments = breakdown?.segments;
    if (!segments) return [];
    return ['full_day', 'morning', 'afternoon']
      .filter((k) => k in segments)
      .map((key) => {
        const item = segments[key] ?? {};
        return {
          key,
          label: SEGMENT_TITLES[key] ?? key,
          item,
          interval: segmentInterval(item),
          baseline: segmentBaseline(key, item),
          dailyClose: key === 'full_day' ? (breakdown.daily_close ?? null) : null,
        };
      });
  }, [data.sessionBreakdown]);

  const leverageRows = useMemo<LeverageRow[]>(() => {
    if (data.session !== 'close' && !data.leverage) return [];
    return ['融资', '融券'].map((name) => ({
      key: name,
      name,
      item: data.leverage?.[name] ?? {},
    }));
  }, [data.leverage, data.session]);

  const chartOption = useMemo(
    () => (data.chart ? buildReportChartOption(data.chart) : null),
    [data.chart],
  );

  const recentMetaNote = useMemo(() => {
    const rw = data.recentWindows;
    if (!rw) return '';
    const halfName =
      rw.half_session === 'morning'
        ? '早盘连续半场'
        : rw.half_session === 'afternoon'
          ? '午后连续半场'
          : '';
    const mins = isFiniteNumber(rw.available_half_minutes)
      ? `已累计 ${rw.available_half_minutes} 分钟`
      : '';
    return [halfName, mins, '均不跨午休拼接'].filter(Boolean).join(' · ') || rw.definition || '';
  }, [data.recentWindows]);

  const safeSources = useMemo(
    () =>
      (data.sources ?? []).filter(
        (item) => typeof item.url === 'string' && /^https:\/\//.test(item.url),
      ),
    [data.sources],
  );

  const sessionLabel = SESSION_LABELS[data.session] ?? data.session;
  const snapshot = data.session === 'close' && data.evidenceSnapshot;
  const evidenceDir = snapshot && /^[a-f0-9]{64}$/.test(snapshot) ? `./evidence/${snapshot}` : null;
  const highlights = data.highlights ?? [];
  const metrics = data.metrics ?? [];

  return (
    <div className={styles.shell}>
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

      <main className={`${styles.wrap} ${styles.main}`}>
        {metrics.length > 0 && (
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
        )}

        {recentRows.length > 0 && (
          <Section
            surface="card"
            title="连续半场滚动量价指标"
            actions={recentMetaNote ? <span className="meta">{recentMetaNote}</span> : undefined}
          >
            <DataTable
              rows={recentRows}
              columns={recentColumns}
              rowKey="key"
              label="连续半场滚动量价指标"
              pageSize={10}
              minWidth={980}
              showFooter={false}
            />
            <p className={styles.sectionNote}>
              {formatThresholdLegend(data.recentWindows?.thresholds)}
            </p>
          </Section>
        )}

        {breakdownRows.length > 0 && (
          <Section
            surface="card"
            title="全天与上下午量价指标"
            actions={
              data.sessionBreakdown?.definition ? (
                <span className="meta">{data.sessionBreakdown.definition}</span>
              ) : undefined
            }
          >
            <DataTable
              rows={breakdownRows}
              columns={breakdownColumns}
              rowKey="key"
              label="全天与上下午量价指标"
              pageSize={10}
              minWidth={920}
              showFooter={false}
            />
            <p className={styles.sectionNote}>
              统计口径：仅连续竞价（上午 09:30–11:30、午后 13:00–14:57），不含开盘／收盘集合竞价与
              15:05–15:30 盘后固定价格成交。全天与上午以 09:31 首分钟开盘价为基准，午后以 11:30
              收价为基准；上午与午后涨跌按乘法衔接为全天，不可直接相加。振幅为（最高 − 最低）÷
              基准，收位、回吐、下影均为占该段高低差的比例。日涨跌以昨收为基准、含开盘跳空与收盘集合竞价；
              较昨日量比为连续竞价同窗口径，与日线常规时段量比可能略有差异。
            </p>
            <p className={styles.sectionNote}>
              {formatThresholdLegend(data.sessionBreakdown?.thresholds)}
            </p>
          </Section>
        )}

        {chartOption && (
          <Section surface="card" title="同窗走势图">
            {data.chart?.description && (
              <p className={styles.sectionNote}>{data.chart.description}</p>
            )}
            <Chart option={chartOption} height={360} />
            {data.chart?.caption && <p className={styles.sectionNote}>{data.chart.caption}</p>}
          </Section>
        )}

        {leverageRows.length > 0 && (
          <Section surface="card" title="融资融券（日终披露）">
            <DataTable
              rows={leverageRows}
              columns={leverageColumns}
              rowKey="key"
              label="融资融券"
              pageSize={10}
              minWidth={560}
              showFooter={false}
            />
          </Section>
        )}

        {data.gaps && data.gaps.length > 0 && (
          <Banner
            type="warning"
            bordered
            closeIcon={null}
            title="数据缺口与口径提示"
            description={
              <ul className={styles.gapList}>
                {data.gaps.map((gap, idx) => (
                  <li key={idx}>{gap}</li>
                ))}
              </ul>
            }
          />
        )}
      </main>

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
    </div>
  );
}
