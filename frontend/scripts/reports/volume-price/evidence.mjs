import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

import { prepareChart } from './chart.mjs';

function sha256(value) {
  return createHash('sha256').update(value).digest('hex');
}

async function readOptionalJson(directory, name) {
  try {
    const raw = await readFile(join(directory, name));
    return { value: JSON.parse(raw.toString('utf8')), hash: sha256(raw) };
  } catch (error) {
    if (error.code === 'ENOENT') return undefined;
    throw error;
  }
}

function matchesReport(data, binding) {
  return (
    binding?.symbol === data.symbol &&
    binding.trade_date === data.tradeDate &&
    binding.slot === data.session &&
    binding.cutoff === `${data.tradeDate}T${data.cutoff}:00+08:00` &&
    binding.context_version === data.contextVersion
  );
}

// 收盘报告的主证据截至 15:00，连续竞价分段可以更早结束。
function matchesMinutes(times, { session, cutoff }) {
  if (session === 'close' && cutoff !== '15:00') return false;
  if (session === 'midday' && cutoff !== '11:30') return false;
  return (
    Array.isArray(times) &&
    times.at(-1) === cutoff &&
    times.every(
      (time, index) =>
        typeof time === 'string' &&
        /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(time) &&
        (index === 0 || time > times[index - 1]),
    )
  );
}

function recordGap(data, gap) {
  data.gaps = [...(data.gaps ?? []), gap];
}

export async function applyEvidence(data, directory) {
  // 由本次匹配结果控制页脚，不能沿用输入中的旧状态。
  data.evidenceMatched = false;
  delete data.evidenceSnapshot;
  delete data.hasSupplementalSnapshot;
  const pinned = data.evidenceRequestId !== undefined;
  if (typeof data.contextVersion !== 'string' || !data.contextVersion.trim()) {
    if (pinned) throw new Error('指定主证据请求时须填写 contextVersion。');
    return;
  }
  const main = await readOptionalJson(directory, 'evidence.json');
  if (!main) {
    if (pinned) throw new Error('未找到指定请求的主证据。');
    return;
  }
  const evidence = main.value;
  if (
    !matchesReport(data, evidence?.binding) ||
    typeof evidence.request_id !== 'string' ||
    !evidence.request_id.trim() ||
    (pinned && data.evidenceRequestId !== evidence.request_id) ||
    !matchesMinutes(evidence.expected_minutes, data)
  ) {
    if (pinned) throw new Error('指定的主证据请求与当前归档不匹配，请核对回执。');
    recordGap(data, '主证据与报告的请求、标的、时段、截止或版本不符，未自动补齐。');
    return;
  }
  data.evidenceMatched = true;
  data.evidenceRequestId = evidence.request_id;

  const extra = await readOptionalJson(directory, 'supplemental-evidence.json');
  let supplemental = extra?.value;
  if (
    supplemental !== undefined &&
    (supplemental?.evidence_request_id !== evidence.request_id ||
      !matchesReport(data, supplemental))
  ) {
    recordGap(data, '补充附件与主证据不匹配，未使用该附件。');
    supplemental = undefined;
  }

  prepareChart(data, evidence);
  if (data.session === 'close') {
    if (data.sessionBreakdown === undefined && evidence.session_breakdown?.segments) {
      const breakdown = evidence.session_breakdown;
      mergeDetails(data, breakdown.segments, supplemental?.session_breakdown);
      breakdown.daily_close ??= buildDailyClose(data, evidence, supplemental);
      data.sessionBreakdown = breakdown;
    }
    const extraHash = extra?.hash ?? '';
    data.hasSupplementalSnapshot = Boolean(supplemental);
    data.evidenceSnapshot = sha256(main.hash + ':' + (supplemental ? extraHash : ''));
    return { mainHash: main.hash, extraHash, snapshot: data.evidenceSnapshot };
  } else if (data.recentWindows === undefined && evidence.recent_windows?.windows) {
    const recent = evidence.recent_windows;
    mergeDetails(data, recent.windows, supplemental?.recent_windows);
    data.recentWindows = recent;
  }
}

function mergeDetails(data, windows, details) {
  if (!details) return;
  for (const [key, window] of Object.entries(windows)) {
    const detail = details[key];
    if (window?.status !== 'ready' || !detail) continue;
    if (
      typeof window.start_minute !== 'string' ||
      typeof window.end_minute !== 'string' ||
      detail.start_minute !== window.start_minute ||
      detail.end_minute !== window.end_minute
    ) {
      recordGap(data, `${key} 的补充窗口与主证据起止分钟不符，未合并。`);
      continue;
    }
    if (detail.order_flow) window.order_flow = detail.order_flow;
    if (detail.tdx_ticks) window.tdx_ticks = detail.tdx_ticks;
  }
}

// 日涨跌以交易所昨收参考价为基准、15:00 收盘集合竞价价为终点，与连续竞价分段涨跌分开列示。
// 昨收只采用与交易日同日的报价快照；历史重采时快照日期不符，昨收与日涨跌留空待核实。
function buildDailyClose(data, evidence, supplemental) {
  const closeBar = evidence.target?.sessions?.[data.tradeDate]?.['15:00'];
  const close = Number.isFinite(closeBar?.close) && closeBar.close > 0 ? closeBar.close : null;
  const quote =
    supplemental?.quote_snapshot?.status === 'ready' ? supplemental.quote_snapshot.parsed : null;
  const quoteOnTradeDate =
    quote?.symbol === data.symbol &&
    typeof quote.quote_time === 'string' &&
    /^\d{14}$/.test(quote.quote_time) &&
    quote.quote_time.slice(0, 8) === data.tradeDate.replaceAll('-', '');
  const previousClose =
    quoteOnTradeDate && Number.isFinite(quote.prev_close) && quote.prev_close > 0
      ? quote.prev_close
      : null;
  return {
    close,
    close_minute: close === null ? null : '15:00',
    previous_close: previousClose,
    previous_close_source: previousClose === null ? null : 'quote_snapshot.prev_close',
    return_pct: close !== null && previousClose !== null ? (close / previousClose - 1) * 100 : null,
  };
}
