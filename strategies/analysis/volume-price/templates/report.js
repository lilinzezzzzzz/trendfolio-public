const byId = (id) => document.getElementById(id);
const dimensionNames = [
  '前序结构',
  '价格位置',
  '价格方向与推进',
  '成交量',
  '主动买卖与盘口',
  '资金净额与 ETF 份额',
  '关键位反馈',
  '相对强弱',
];
const sessionNames = { intraday: '盘中分析', midday: '午间收盘', close: '日终收盘' };
const reviewWindows = { intraday: '盘中窗口', midday: '午间', close: '日终' };
const reportTones = ['key', 'up', 'down', 'caution'];
const chartStyles = [
  { colorToken: '--chart-target-line', dash: [] },
  { colorToken: '--chart-peer-line', dash: [5, 4] },
];
const formatPercent = (value) => (Number.isFinite(value) ? value.toFixed(2) + '%' : '待核实');

function append(parent, tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  parent.append(element);
  return element;
}

function writeRows(id, names, rows = {}) {
  for (const name of names) {
    const { judgment, evidence, tone } = rows[name] || {};
    const row = append(byId(id), 'tr');
    append(row, 'th', name).scope = 'row';
    const label = judgment || '待核实';
    const judgmentTone = judgment ? tone : 'caution';
    const cell = append(row, 'td');
    if (reportTones.includes(judgmentTone)) {
      append(cell, 'mark', label).dataset.tone = judgmentTone;
    } else {
      cell.textContent = label;
    }
    append(row, 'td', evidence || '资料覆盖待核实。');
  }
}

function drawTrend(canvas, points, seriesCount, selected, afternoonStart) {
  const context = canvas.getContext('2d');
  const values = points
    .flatMap((point) => point.returns.slice(0, seriesCount))
    .filter(Number.isFinite);
  const { width, height } = canvas.getBoundingClientRect();
  if (!context || !values.length || !width || !height) return;

  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  context.scale(scale, scale);

  const margin = { top: afternoonStart > 0 ? 30 : 16, right: 26, bottom: 30, left: 48 };
  const minValue = Math.min(...values);
  const maxValue = Math.max(...values);
  const valuePad = Math.max((maxValue - minValue) * 0.08, 0.25);
  const min = minValue - valuePad;
  const max = maxValue + valuePad;
  const first = points[0].minute;
  const span = points.at(-1).minute - first;
  const x = (minute) =>
    margin.left + ((minute - first) / span) * (width - margin.left - margin.right);
  const y = (value) =>
    margin.top + ((max - value) / (max - min)) * (height - margin.top - margin.bottom);

  const theme = getComputedStyle(canvas);
  context.font = `12px ${theme.fontFamily}`;
  context.fillStyle = theme.getPropertyValue('--semi-color-text-2');
  context.strokeStyle = theme.getPropertyValue('--semi-color-border');
  context.textAlign = 'right';
  context.textBaseline = 'middle';
  for (let step = 0; step <= 4; step++) {
    const value = min + ((max - min) * step) / 4;
    context.beginPath();
    context.moveTo(margin.left, y(value));
    context.lineTo(width - margin.right, y(value));
    context.stroke();
    context.fillText(formatPercent(value), margin.left - 5, y(value));
  }

  const labelLimit = width < 470 ? 4 : 6;
  const labelIndexes = new Set(
    Array.from({ length: labelLimit }, (_, i) =>
      Math.round((i * (points.length - 1)) / (labelLimit - 1)),
    ),
  );
  context.textAlign = 'center';
  context.textBaseline = 'top';
  let lastLabelX = -Infinity;
  for (const [i, point] of points.entries()) {
    const labelX = x(point.minute);
    if (!labelIndexes.has(i) || labelX - lastLabelX < 45) continue;
    context.fillText(point.time, labelX, height - margin.bottom + 8);
    lastLabelX = labelX;
  }

  if (afternoonStart > 0) {
    const breakX = (x(points[afternoonStart - 1].minute) + x(points[afternoonStart].minute)) / 2;
    context.textAlign = breakX > width - 60 ? 'right' : 'center';
    context.fillText('午后开盘', breakX, 4);
    context.beginPath();
    context.moveTo(breakX, margin.top - 4);
    context.lineTo(breakX, height - margin.bottom);
    context.strokeStyle = theme.getPropertyValue('--semi-color-text-2');
    context.setLineDash([5, 5]);
    context.stroke();
    context.setLineDash([]);
  }

  const selectedPoint = points[selected];
  const selectedX = x(selectedPoint.minute);
  context.beginPath();
  context.moveTo(selectedX, margin.top);
  context.lineTo(selectedX, height - margin.bottom);
  context.strokeStyle = theme.getPropertyValue('--semi-color-text-2');
  context.setLineDash([2, 4]);
  context.stroke();
  context.setLineDash([]);

  for (let i = 0; i < seriesCount; i++) {
    const { colorToken, dash } = chartStyles[i];
    const color = theme.getPropertyValue(colorToken);
    context.strokeStyle = color;
    context.fillStyle = color;
    context.lineWidth = 2.5;
    context.lineJoin = 'round';
    context.setLineDash(dash);
    context.beginPath();
    let connected = false;
    for (const point of points) {
      const value = point.returns[i];
      if (!Number.isFinite(value)) {
        connected = false;
        continue;
      }
      if (connected && point !== points[afternoonStart]) context.lineTo(x(point.minute), y(value));
      else context.moveTo(x(point.minute), y(value));
      connected = true;
    }
    context.stroke();
    context.setLineDash([]);
    for (const point of points) {
      const value = point.returns[i];
      if (!Number.isFinite(value)) continue;
      context.beginPath();
      context.arc(x(point.minute), y(value), 2.2, 0, 2 * Math.PI);
      context.fill();
    }
    const selectedValue = selectedPoint.returns[i];
    if (Number.isFinite(selectedValue)) {
      context.beginPath();
      context.arc(selectedX, y(selectedValue), 4.5, 0, 2 * Math.PI);
      context.fill();
    }
  }
  return points.map((point) => x(point.minute));
}

function fillChart(chart = {}, intraday) {
  const series = chart.series || [];
  const points = chart.points || [];
  const validTimes = points.every(
    (point, index) =>
      Number.isFinite(point.minute) &&
      typeof point.time === 'string' &&
      (index === 0 || point.minute > points[index - 1].minute) &&
      Array.isArray(point.returns) &&
      point.returns.length === series.length &&
      (point.returns.every(Number.isFinite) || point.returns.every((value) => value === null)),
  );
  const validSeries =
    validTimes &&
    (series.length === 1 || series.length === 2) &&
    points.filter((point) => point.returns.every(Number.isFinite)).length >= 2;
  if (!validSeries) {
    byId('chart-description').textContent = chart.description || '可比时点不足，走势待核实。';
    return;
  }
  byId('chart-description').textContent = chart.description || '涨跌幅按各自记录的基准计算。';
  byId('chart-caption').textContent = chart.caption || '图中连线连接已核对的时点。';
  const afternoonStart = intraday ? points.findIndex((point) => point.time >= '13:01') : -1;
  if (afternoonStart > 0) {
    const caption = byId('chart-caption');
    const noon = points.find((point) => point.time === '11:30');
    const latest = points.at(-1);
    append(caption, 'span', ' 午休分界：11:30 午收，13:00 午后开盘。');
    const changes = series.map((label, index) => {
      const base = noon?.prices?.[index];
      const price = latest.prices?.[index];
      if (!Number.isFinite(base) || base <= 0 || !Number.isFinite(price)) return label + ' 待核实';
      const change = (price / base - 1) * 100;
      return label + ' ' + (change > 0 ? '+' : '') + formatPercent(change);
    });
    append(caption, 'span', ' ' + latest.time + ' 较午收：' + changes.join('，') + '。');
  }
  const picker = byId('chart-minute');
  for (const point of points) picker.add(new Option(point.time));
  const tooltip = byId('chart-tooltip');
  const tooltipTime = append(tooltip, 'strong');
  const readings = series.map((label, index) => {
    const entry = append(byId('chart-legend'), 'span', undefined, index === 1 ? 'index' : '');
    append(entry, 'b').setAttribute('aria-hidden', 'true');
    append(entry, 'span', label, 'series-label');
    const tipRow = append(tooltip, 'div');
    tipRow.append(label + '  ');
    return [entry, tipRow].map((row) => ({
      price: append(row, 'strong'),
      change: append(row, 'strong', undefined, 'chart-return'),
    }));
  });
  byId('chart').hidden = false;
  const canvas = byId('chart-canvas');
  let positions = [];
  function draw() {
    const selected = picker.selectedIndex;
    const point = points[selected];
    tooltipTime.textContent = point.time;
    point.returns.forEach((value, index) => {
      const price = point.prices?.[index];
      const unit = chart.priceUnits?.[index];
      const quote =
        Number.isFinite(value) && Number.isFinite(price) && (unit === '元' || unit === '点')
          ? price.toFixed(unit === '元' ? 3 : 2) + ' ' + unit
          : '价格待核实';
      const change = (value > 0 ? '+' : '') + formatPercent(value);
      for (const reading of readings[index]) {
        reading.price.textContent = quote;
        reading.change.textContent = change;
        if (Number.isFinite(value) && value !== 0) {
          reading.change.dataset.tone = value > 0 ? 'up' : 'down';
        } else {
          delete reading.change.dataset.tone;
        }
      }
    });
    positions = drawTrend(canvas, points, series.length, selected, afternoonStart) || [];
  }
  function selectAt(event) {
    if (!positions.length) return;
    const bounds = canvas.getBoundingClientRect();
    const pointerX = event.clientX - bounds.left;
    const selected = positions.reduce(
      (nearest, pos, index) =>
        Math.abs(pos - pointerX) < Math.abs(positions[nearest] - pointerX) ? index : nearest,
      0,
    );
    if (picker.selectedIndex !== selected) {
      picker.selectedIndex = selected;
      draw();
    }
    tooltip.hidden = false;
    const pointerY = event.clientY - bounds.top;
    const gap = 12;
    const left =
      pointerX + gap + tooltip.offsetWidth <= bounds.width
        ? pointerX + gap
        : pointerX - tooltip.offsetWidth - gap;
    const top =
      pointerY + gap + tooltip.offsetHeight <= bounds.height
        ? pointerY + gap
        : pointerY - tooltip.offsetHeight - gap;
    tooltip.style.left = Math.max(0, left) + 'px';
    tooltip.style.top = Math.max(0, top) + 'px';
  }
  picker.selectedIndex = points.length - 1;
  function hideTooltip() {
    tooltip.hidden = true;
  }
  picker.addEventListener('focus', hideTooltip);
  canvas.addEventListener('pointerleave', (event) => {
    if (event.pointerType !== 'touch') hideTooltip();
  });
  canvas.addEventListener('pointercancel', hideTooltip);
  picker.addEventListener('change', draw);
  picker.addEventListener('keydown', (event) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const step = event.key === 'ArrowLeft' ? -1 : 1;
    picker.selectedIndex = Math.max(0, Math.min(points.length - 1, picker.selectedIndex + step));
    draw();
  });
  canvas.addEventListener('pointermove', selectAt);
  canvas.addEventListener('pointerdown', selectAt);
  draw();
  window.addEventListener('resize', draw, { passive: true });
  window.addEventListener('beforeprint', draw);
}

function fillReport(data) {
  const session = sessionNames[data.session];
  if (!data.symbol || !data.name || typeof session !== 'string' || !data.tradeDate || !data.cutoff)
    return;
  const reviewEndpoint = byId('review-endpoint');
  const review = reviewEndpoint ? data.review : undefined;
  const windowName = reviewEndpoint ? reviewWindows[data.session] : session;
  let reportName = session;
  if (reviewEndpoint) reportName = review?.targetCutoff ? '历史复盘' : windowName + '复盘';
  const title = data.symbol + ' ' + data.name + '｜' + reportName;
  document.title = title;
  byId('report-title').textContent = title;
  byId('report-meta').textContent = [
    data.tradeDate,
    review?.targetCutoff && '目标截止 ' + review.targetCutoff,
    (reviewEndpoint ? '证据截至（北京时间） ' : '北京时间截至 ') + data.cutoff,
    data.window && '观察 ' + data.window,
    windowName,
    data.strategy,
  ]
    .filter(Boolean)
    .join(' · ');
  byId('report-summary').textContent = data.summary || '结论待核实。';
  byId('report-status').textContent = data.status || '证据覆盖待核实。';
  byId('report-scope').textContent = [
    data.generatedAt && '生成于 ' + data.generatedAt,
    data.contextVersion && '依据版本 ' + data.contextVersion,
    data.evidenceMode,
  ]
    .filter(Boolean)
    .join(' · ');
  for (const metric of (data.metrics || []).slice(0, 3)) {
    const card = append(byId('report-metrics'), 'article', undefined, 'metric');
    if (reportTones.includes(metric.tone)) card.dataset.tone = metric.tone;
    append(card, 'p', metric.label, 'label');
    append(card, 'p', metric.value, 'value');
    if (metric.detail) append(card, 'p', metric.detail, 'detail');
  }
  byId('report-metrics').hidden = !byId('report-metrics').children.length;
  writeRows('dimension-rows', dimensionNames, data.dimensions);
  if (data.session === 'close') {
    writeRows('leverage-rows', ['融资', '融券'], data.leverage);
    byId('leverage').hidden = false;
  }
  const stageList = byId('report-stages');
  const stageTag = reviewEndpoint ? 'li' : 'article';
  for (const stage of data.stages || []) {
    const card = append(stageList, stageTag, undefined, 'stage');
    if (reportTones.includes(stage.tone)) card.dataset.tone = stage.tone;
    append(card, 'h3', stage.title);
    append(card, 'p', stage.body);
  }
  if (reviewEndpoint) {
    reviewEndpoint.textContent = review?.endpoint || '窗口终点待核实。';
    for (const { original, assessment } of review?.comparisons || []) {
      const item = append(byId('review-comparison-list'), 'li');
      append(item, 'p', '原判断：' + original);
      append(item, 'p', '复核结果：' + assessment);
    }
    for (const item of review?.laterEvidence || []) {
      append(byId('review-later-evidence-list'), 'li', item);
    }
    byId('review-comparisons').hidden = !byId('review-comparison-list').children.length;
    byId('review-later-evidence').hidden = !byId('review-later-evidence-list').children.length;
  }
  const gaps = data.gaps?.length ? data.gaps : ['证据缺口尚待核对。'];
  for (const gap of gaps) append(byId('report-gaps'), 'li', gap);
  for (const source of data.sources || []) {
    if (typeof source.url !== 'string' || !/^https:\/\//.test(source.url)) continue;
    append(append(byId('report-sources'), 'li'), 'a', source.label).href = source.url;
  }
  byId('report').hidden = false;
  byId('report-footer').hidden = false;
  fillChart(data.chart, data.session === 'intraday' && !reviewEndpoint);
}

try {
  fillReport(JSON.parse(byId('report-data').textContent));
} catch {
  byId('report-summary').textContent = '报告数据无法读取。请核对填入的 JSON。';
}
