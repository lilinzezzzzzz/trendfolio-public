import { Tag } from '@douyinfe/semi-ui';
import { numberToneClass } from '@/lib/format';
import {
  formatPrice,
  formatSignedPercent,
  isFiniteNumber,
  trendToTagColor,
  formatCnyUnsigned,
  formatCnySigned,
} from './format';
import type { IndicatorRow } from './indicator-rows';
import type { DailyCloseData, WindowMetricItem } from '../../../contracts/volume-price/schema';
import styles from './volume-price-report.module.css';

function formatDailyClose(daily: DailyCloseData): string {
  if (!isFiniteNumber(daily.return_pct)) return '日涨跌（较昨收）待核实';
  return `日涨跌 ${formatSignedPercent(daily.return_pct)}（昨收 ${formatPrice(
    daily.previous_close,
  )} → ${daily.close_minute ?? ''} 收盘 ${formatPrice(daily.close)}）`;
}

export function PriceTrendCell({
  row: { item, baseline, dailyClose },
  includeLocal,
}: {
  row: IndicatorRow;
  includeLocal: boolean;
}) {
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
        <span className={numberToneClass(item.return_pct)}>
          {formatSignedPercent(item.return_pct)}
        </span>
      </span>
      {baseline && <span className={styles.cellSub}>{baseline}</span>}
      {shapeParts.length > 0 && <span className={styles.cellSub}>{shapeParts.join(' · ')}</span>}
      {dailyClose && <span className={styles.cellSub}>{formatDailyClose(dailyClose)}</span>}
    </div>
  );
}

type ItemProps = { item: WindowMetricItem };
export function TradeSideCell({ item }: ItemProps) {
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
}

export function FundFlowCell({ item }: ItemProps) {
  const mainCny =
    item.order_flow?.status === 'ready' ? item.order_flow.main_cny : item.order_flow_main_cny;
  const superCny =
    item.order_flow?.status === 'ready' ? item.order_flow.super_cny : item.order_flow_super_cny;
  const smallCny =
    item.order_flow?.status === 'ready' ? item.order_flow.small_cny : item.order_flow_small_cny;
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
        <span className={`${styles.cellPrimary} ${numberToneClass(mainCny)}`}>
          {`主力 ${formatCnySigned(mainCny)}`}
        </span>
        {subParts.length > 0 && <span className={styles.cellSub}>{subParts.join(' · ')}</span>}
      </div>
    );
  }
  if (isFiniteNumber(tdxNet)) {
    return (
      <span className={`${styles.cellPrimary} ${numberToneClass(tdxNet)}`}>
        {`TDX ${formatCnySigned(tdxNet)}`}
      </span>
    );
  }
  return (
    <Tag size="small" color="grey" type="light">
      待补充
    </Tag>
  );
}

export function DistributionCell({ item }: ItemProps) {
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
}
