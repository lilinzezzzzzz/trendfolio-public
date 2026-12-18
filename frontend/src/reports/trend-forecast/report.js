/* global document, window, getComputedStyle */
const byId = (id) => document.getElementById(id);
const reviewNames = { interim: '预测阶段复核', expiry: '预测到期验证', unknown: '预测复核' };
const formatPrice = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 3,
  maximumFractionDigits: 6,
}).format;

function append(parent, tag, text) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  parent.append(element);
  return element;
}

function writeFacts(listId, facts) {
  const list = byId(listId);
  for (const [label, value] of facts) {
    if (!value) continue;
    const item = append(list, 'li');
    append(item, 'strong', label + '　');
    item.append(value);
  }
}

function writeRow(tableId, label, cells) {
  const row = append(byId(tableId), 'tr');
  append(row, 'th', label).scope = 'row';
  for (const value of cells) append(row, 'td', value);
}

function drawDailyChart(canvas, points, levels) {
  const context = canvas.getContext('2d');
  const { width, height } = canvas.getBoundingClientRect();
  const left = 55;
  const right = width - 22;
  const top = 13;
  const bottom = height - 26;
  if (!context || right <= left || bottom <= top) return;

  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  context.scale(scale, scale);

  const values = points.map((point) => point.close).filter(Number.isFinite);
  for (const { low, high } of levels) values.push(low, high);
  const lowest = Math.min(...values);
  const highest = Math.max(...values);
  const span = Math.max(highest - lowest, highest * 0.02);
  const min = Math.max(0, lowest - span * 0.1);
  const max = highest + span * 0.1;
  const x = (index) => left + (index / (points.length - 1)) * (right - left);
  const y = (price) => top + ((max - price) / (max - min)) * (bottom - top);

  const theme = getComputedStyle(canvas);
  context.font = `12px ${theme.fontFamily}`;
  context.fillStyle = theme.getPropertyValue('--semi-color-text-2');
  context.strokeStyle = theme.getPropertyValue('--semi-color-border');
  context.textAlign = 'right';
  context.textBaseline = 'middle';
  for (let tick = 0; tick <= 4; tick++) {
    const price = min + ((max - min) * tick) / 4;
    context.beginPath();
    context.moveTo(left, y(price));
    context.lineTo(right, y(price));
    context.stroke();
    context.fillText(price.toFixed(3), left - 6, y(price));
  }

  context.textAlign = 'center';
  context.textBaseline = 'top';
  const dateCount = Math.min(points.length, width < 470 ? 4 : 6);
  for (let tick = 0; tick < dateCount; tick++) {
    const index = Math.round((tick * (points.length - 1)) / (dateCount - 1));
    context.fillText(points[index].date.slice(5), x(index), bottom + 8);
  }

  context.setLineDash([4, 4]);
  for (const { low, high, color, background } of levels) {
    const bandTop = y(high);
    const bandBottom = y(low);
    context.fillStyle = background;
    context.fillRect(left, bandTop, right - left, bandBottom - bandTop);
    context.strokeStyle = color;
    context.beginPath();
    context.moveTo(left, bandTop);
    context.lineTo(right, bandTop);
    if (high > low) {
      context.moveTo(left, bandBottom);
      context.lineTo(right, bandBottom);
    }
    context.stroke();
  }

  context.setLineDash([]);
  const lineColor = theme.getPropertyValue('--semi-color-primary');
  context.strokeStyle = lineColor;
  context.fillStyle = lineColor;
  context.lineWidth = 2.5;
  context.lineJoin = 'round';
  context.beginPath();
  let connected = false;
  for (const [index, { close }] of points.entries()) {
    if (close === null) {
      connected = false;
      continue;
    }
    if (connected) context.lineTo(x(index), y(close));
    else context.moveTo(x(index), y(close));
    connected = true;
  }
  context.stroke();
  for (const [index, { close }] of points.entries()) {
    if (close === null) continue;
    context.beginPath();
    context.arc(x(index), y(close), 2.2, 0, 2 * Math.PI);
    context.fill();
  }
}

function fillDailyChart(chart) {
  byId('daily-chart').hidden = false;
  byId('daily-chart-caption').textContent = chart.caption;
  const legend = byId('daily-chart-legend');
  const levels = (chart.levels || []).map(({ label, low, high = low, tone = 'key' }) => {
    const entry = append(legend, 'span');
    entry.className = high > low ? 'level-band' : 'level-line';
    entry.dataset.tone = tone;
    append(entry, 'b').setAttribute('aria-hidden', 'true');
    const price = high > low ? formatPrice(low) + '–' + formatPrice(high) : formatPrice(low);
    append(entry, 'span', label + ' ' + price + ' 元');
    const style = getComputedStyle(entry);
    return {
      low,
      high,
      color: style.getPropertyValue('--tone-text'),
      background: style.getPropertyValue('--tone-background'),
    };
  });
  for (const { date, close } of chart.points) {
    writeRow('daily-chart-rows', date, [close === null ? '待核实' : formatPrice(close)]);
  }

  const canvas = byId('daily-chart-canvas');
  const draw = () => drawDailyChart(canvas, chart.points, levels);
  draw();
  window.addEventListener('resize', draw, { passive: true });
  window.addEventListener('beforeprint', draw);
}

function fillForecast(forecast) {
  writeFacts('forecast-horizon', [
    ['预测交易日', forecast.window],
    ['到期复核', forecast.checkAt],
    ['验证标准', forecast.criterion],
  ]);
  for (const { title, body } of forecast.drivers || []) {
    const item = append(byId('driver-list'), 'li');
    append(item, 'h3', title);
    append(item, 'p', body);
  }
  for (const [key, label] of [
    ['base', '基准'],
    ['improved', '改善'],
    ['worse', '恶化'],
  ]) {
    const { observation, conditions, invalidation, checkAt } = forecast.scenarios[key];
    writeRow('scenario-rows', label, [observation, conditions, invalidation, checkAt]);
  }
  byId('forecast-scope').hidden = false;
  byId('scenarios').hidden = false;
  byId('forecast-drivers').hidden = !byId('driver-list').children.length;
}

function fillReview(review) {
  const prediction = review.original || {};
  writeFacts('original-facts', [
    ['原预测笔记', prediction.noteId || '原预测记录待核实'],
    ['原发布时间', prediction.publishedAt],
    ['原预测期限', prediction.window],
    ['原验证标准', prediction.criterion || '待核实'],
    ['原框架版本', prediction.framework],
    ['原证据截止', prediction.cutoff],
    ['原冻结版本', prediction.contextVersion],
    ['原预测及证据路径', prediction.evidencePaths?.join('、')],
  ]);
  byId('observed-window').textContent = '本次实际观察范围　' + review.observedWindow;
  for (const { item, original, actual, verdict } of review.checks) {
    writeRow('check-rows', item, [original, actual, verdict]);
  }
  byId('review-scope').hidden = false;
  byId('review-checks').hidden = false;
}

function fillReport(data) {
  if (!data.kind) return;
  const isForecast = data.kind === 'forecast';
  const reportName = isForecast ? '趋势预测' : reviewNames[data.review.stage];
  const title = data.symbol + ' ' + data.name + '｜' + reportName;
  document.title = title;
  byId('report-title').textContent = title;
  byId('report-meta').textContent = `生成于 ${data.generatedAt} · 证据截至 ${data.cutoff}`;
  byId('report-summary').textContent = data.summary;
  if (isForecast) fillForecast(data.forecast);
  else fillReview(data.review);

  writeFacts('evidence-facts', [
    ['框架版本', data.framework],
    ['冻结上下文版本', data.contextVersion],
    ['本次证据路径', data.evidencePaths?.join('、')],
  ]);
  if (data.model) {
    writeFacts('model-facts', [
      ['模型', data.model.name],
      ['实现版本', data.model.version],
      ['日期与窗口', data.model.window],
      ['模型输出及对照结果', data.model.result],
    ]);
    byId('model').hidden = false;
  }
  for (const gap of data.gaps || []) append(byId('gap-list'), 'li', gap);
  for (const { label, url } of data.sources || []) {
    if (typeof url !== 'string' || !/^https:\/\//.test(url)) continue;
    append(append(byId('source-list'), 'li'), 'a', label).href = url;
  }
  byId('gaps').hidden = !byId('gap-list').children.length;
  byId('sources').hidden = !byId('source-list').children.length;
  byId('report').hidden = false;
  if (isForecast && data.forecast.dailyChart) fillDailyChart(data.forecast.dailyChart);
}

try {
  fillReport(JSON.parse(byId('report-data').textContent));
} catch {
  byId('report-summary').textContent = '报告数据无法读取。请核对填入的 JSON。';
}
