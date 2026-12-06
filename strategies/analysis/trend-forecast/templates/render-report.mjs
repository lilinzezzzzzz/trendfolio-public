import { readFile } from 'node:fs/promises';
import { writeHtmlReport } from '../../../_shared/write-html-report.mjs';

const [inputPath, outputPath, ...extraArgs] = process.argv.slice(2);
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

try {
  if (!inputPath || !outputPath || extraArgs.length) {
    throw new Error('用法：node render-report.mjs <报告数据 JSON> <输出 HTML>');
  }
  const data = JSON.parse(await readFile(inputPath, 'utf8'));
  validate(data);
  await writeHtmlReport(new URL('./report.html', import.meta.url), data, outputPath);
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
