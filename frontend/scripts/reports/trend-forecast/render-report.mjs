import { readFile } from 'node:fs/promises';
import { writeReport } from '../write-report.mjs';

const templateUrl = new URL(
  '../../../src/features/trend-forecast-report/report.html',
  import.meta.url,
);
const hasText = (value) => typeof value === 'string' && value.trim().length > 0;

function requireText(record, fields, prefix = '') {
  for (const field of fields) {
    if (!hasText(record?.[field])) throw new Error(`请填写 ${prefix}${field}。`);
  }
}

function checkList(value, name) {
  if (!Array.isArray(value)) throw new Error(`${name} 须为列表。`);
  return value;
}

function validateDailyChart(chart) {
  const hasPrice = (value) => Number.isFinite(value) && value > 0;
  requireText(chart, ['caption'], 'forecast.dailyChart.');
  const points = checkList(chart.points, 'forecast.dailyChart.points');
  let previousDate = '';
  let observed = 0;
  for (const point of points) {
    const date = point?.date;
    const timestamp = Date.parse(date);
    if (
      !Number.isFinite(timestamp) ||
      new Date(timestamp).toISOString().slice(0, 10) !== date ||
      date <= previousDate
    ) {
      throw new Error('日线交易日须以 YYYY-MM-DD 填写，严格按升序排列。');
    }
    previousDate = date;
    if (point.close === null) continue;
    if (!hasPrice(point.close)) throw new Error('日线收盘价须为正数，缺失时填 null。');
    observed++;
  }
  if (observed < 2) throw new Error('日线走势图至少需要两个已核实的收盘价。');

  for (const level of checkList(chart.levels ?? [], 'forecast.dailyChart.levels')) {
    requireText(level, ['label'], 'forecast.dailyChart.levels[].');
    const { low, high = low, tone = 'key' } = level;
    if (!hasPrice(low) || !hasPrice(high) || high < low) {
      throw new Error('关键价位须为正数，区间上限不得低于下限。');
    }
    if (!['key', 'up', 'down', 'caution'].includes(tone)) {
      throw new Error('关键价位色标须为 key、up、down 或 caution。');
    }
  }
}

function validate(data) {
  requireText(data, [
    'kind',
    'symbol',
    'name',
    'summary',
    'framework',
    'contextVersion',
    'cutoff',
    'generatedAt',
  ]);
  if (data.kind === 'forecast') {
    requireText(data.forecast, ['window', 'checkAt', 'criterion'], 'forecast.');
    for (const key of ['base', 'improved', 'worse']) {
      requireText(
        data.forecast.scenarios?.[key],
        ['observation', 'conditions', 'invalidation', 'checkAt'],
        `forecast.scenarios.${key}.`,
      );
    }
    for (const driver of checkList(data.forecast.drivers ?? [], 'forecast.drivers')) {
      requireText(driver, ['title', 'body'], 'forecast.drivers[].');
    }
    if (data.forecast.dailyChart !== undefined) validateDailyChart(data.forecast.dailyChart);
  } else if (data.kind === 'review') {
    requireText(data.review, ['stage', 'observedWindow'], 'review.');
    if (!['interim', 'expiry', 'unknown'].includes(data.review.stage)) {
      throw new Error('review.stage 须为 interim、expiry 或 unknown。');
    }
    const checks = checkList(data.review.checks, 'review.checks');
    if (!checks.length) throw new Error('请至少填写一项复核结果或无法验证的原因。');
    for (const check of checks)
      requireText(check, ['item', 'original', 'actual', 'verdict'], 'review.checks[].');
  } else {
    throw new Error('kind 须为 forecast 或 review。');
  }

  for (const [name, list] of [
    ['evidencePaths', data.evidencePaths ?? []],
    ['review.original.evidencePaths', data.review?.original?.evidencePaths ?? []],
    ['gaps', data.gaps ?? []],
  ]) {
    if (!checkList(list, name).every(hasText)) throw new Error(`${name} 须为非空文字的列表。`);
  }
  for (const source of checkList(data.sources ?? [], 'sources')) {
    requireText(source, ['label', 'url'], 'sources[].');
  }
  if (data.model) requireText(data.model, ['name', 'version', 'window', 'result'], 'model.');
}

export async function renderReportFile(inputPath, outputPath) {
  const data = JSON.parse(await readFile(inputPath, 'utf8'));
  validate(data);
  const template = await readFile(templateUrl, 'utf8');
  const stylesheet = /<link rel="stylesheet" href="([^"]+)" \/>/;
  const cssPath = template.match(stylesheet)?.[1];
  if (!cssPath) throw new Error('HTML 模板缺少报告样式表。');
  const [css, script] = await Promise.all([
    readFile(new URL(cssPath, templateUrl), 'utf8'),
    readFile(new URL('./report.js', templateUrl), 'utf8'),
  ]);
  const safeCss = css.replace(/<\/style/gi, '<\\/style');
  const safeScript = script.replace(/<\/script/gi, '<\\/script');
  const payload = JSON.stringify(data, null, 2).replaceAll('<', '\\u003c');
  const html = template
    .replace(stylesheet, () => `<style>\n${safeCss}</style>`)
    .replace(
      /(<script type="application\/json" id="report-data">)[\s\S]*?(<\/script>)/,
      (_, start, end) => `${start}\n${payload}\n${end}`,
    )
    .replace('<script src="./report.js"></script>', () => `<script>\n${safeScript}</script>`);

  await writeReport(outputPath, html);
}

if (import.meta.main) {
  const [inputPath, outputPath, ...extraArgs] = process.argv.slice(2);
  try {
    if (!inputPath || !outputPath || extraArgs.length) {
      throw new Error('用法：node render-report.mjs <报告数据 JSON> <输出 HTML>');
    }
    await renderReportFile(inputPath, outputPath);
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
