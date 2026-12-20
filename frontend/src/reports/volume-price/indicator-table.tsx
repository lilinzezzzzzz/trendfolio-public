import { Tag } from '@douyinfe/semi-ui';
import type { ReactNode } from 'react';
import { Section } from '@/components/content-section';
import { DataTable, type Column } from '@/components/data-table';

import {
  formatShares,
  formatThresholdLegend,
  isFiniteNumber,
  ratioLabelToTagColor,
} from './format';
import { buildRecentRows, buildSessionRows, type IndicatorRow } from './indicator-rows';
import { PriceTrendCell, TradeSideCell, FundFlowCell, DistributionCell } from './indicator-cells';
import type {
  RecentWindowsPayload,
  SessionBreakdownPayload,
} from '../../../contracts/volume-price/schema';
import styles from './volume-price-report.module.css';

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

function readyCell(render: (item: IndicatorRow['item']) => ReactNode) {
  return ({ item }: IndicatorRow) =>
    item.status === 'ready' ? render(item) : <span className="secondary-text">—</span>;
}

function buildIndicatorColumns(includeLocal: boolean): Column<IndicatorRow>[] {
  const columns: Column<IndicatorRow>[] = [
    {
      title: includeLocal ? '窗口' : '时段',
      rowHeader: true,
      sticky: true,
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
      cell: (row) => <PriceTrendCell row={row} includeLocal={includeLocal} />,
    },
    {
      title: '成交量 / 均价',
      cell: readyCell((item) => {
        return (
          <div>
            <span className={styles.cellPrimary}>{formatShares(item.volume_shares)}</span>
            {isFiniteNumber(item.vwap) && (
              <span className={styles.cellSub}>{`均价 ${item.vwap.toFixed(3)} 元`}</span>
            )}
          </div>
        );
      }),
    },
  ];

  if (includeLocal) {
    columns.push({
      title: '环比前窗',
      cell: readyCell((item) => {
        const sub = item.local_window
          ? `前窗 ${item.local_window.replace('-', '–')}`
          : item.local_reason || '';
        return renderRatioCell(item.local_label, item.local_ratio, sub);
      }),
    });
  }

  columns.push(
    {
      title: '较昨日同窗',
      cell: readyCell((item) => {
        const sub =
          isFiniteNumber(item.previous_session_ratio) && item.previous_session
            ? `较 ${item.previous_session.slice(5)} 同窗`
            : item.previous_session_reason || '';
        return renderRatioCell(item.previous_session_label, item.previous_session_ratio, sub);
      }),
    },
    {
      title: '买盘 / 卖盘（TDX）',
      cell: readyCell((item) => <TradeSideCell item={item} />),
    },
    { title: '资金流（净额）', cell: readyCell((item) => <FundFlowCell item={item} />) },
    { title: '筹码分布（POC）', cell: readyCell((item) => <DistributionCell item={item} />) },
  );

  return columns;
}

const recentColumns = buildIndicatorColumns(true);
const breakdownColumns = buildIndicatorColumns(false);

function recentNote(rw: RecentWindowsPayload) {
  const halfName =
    rw.half_session === 'morning'
      ? '早盘连续半场'
      : rw.half_session === 'afternoon'
        ? '午后连续半场'
        : '';
  const mins = isFiniteNumber(rw.available_half_minutes)
    ? `已累计 ${rw.available_half_minutes} 分钟`
    : '';
  return [halfName, mins, '均不跨午休拼接'].filter(Boolean).join(' · ');
}

export function RecentIndicators({ recent }: { recent?: RecentWindowsPayload }) {
  if (!recent) return null;
  const recentRows = buildRecentRows(recent);
  if (!recentRows.length) return null;
  return (
    <Section
      surface="card"
      title="连续半场滚动量价指标"
      actions={<span className="meta">{recentNote(recent)}</span>}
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
      <p className={styles.sectionNote}>{formatThresholdLegend(recent.thresholds)}</p>
    </Section>
  );
}

export function SessionIndicators({ breakdown }: { breakdown?: SessionBreakdownPayload }) {
  if (!breakdown) return null;
  const breakdownRows = buildSessionRows(breakdown);
  if (!breakdownRows.length) return null;
  return (
    <Section
      surface="card"
      title="全天与上下午量价指标"
      actions={
        breakdown.definition ? <span className="meta">{breakdown.definition}</span> : undefined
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
      <p className={styles.sectionNote}>{formatThresholdLegend(breakdown.thresholds)}</p>
    </Section>
  );
}
