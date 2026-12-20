import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { renderReportFile as renderTrend } from '../../../scripts/reports/trend-forecast/render-report.mjs';
import { CONTEXT_VERSION, createFixtureDir, writeJson, extractEmbeddedJson } from '../fixtures.mjs';

test('趋势报告命令从前端源码目录内联模板资源', async (context) => {
  const { dir } = createFixtureDir(context);
  const script = fileURLToPath(
    new URL('../../../scripts/reports/trend-forecast/render-report.mjs', import.meta.url),
  );
  const data = {
    kind: 'review',
    symbol: '588170',
    name: '合成测试ETF',
    summary: '合成复核',
    framework: 'synthetic',
    contextVersion: CONTEXT_VERSION,
    cutoff: '2026-11-27T15:00:00+08:00',
    generatedAt: '2026-11-27T16:00:00+08:00',
    review: {
      stage: 'expiry',
      observedWindow: '合成时段',
      checks: [{ item: '合成指标', original: '持平', actual: '持平', verdict: '符合' }],
    },
  };
  writeJson(join(dir, 'input.json'), data);
  execFileSync(process.execPath, [script, 'input.json', 'report.html'], { cwd: dir });
  const html = readFileSync(join(dir, 'report.html'), 'utf8');
  assert.deepEqual(extractEmbeddedJson(html), data);
  assert.ok(html.includes('<style>') && html.includes('<script>'));
  assert.ok(!html.includes('./report.css') && !html.includes('./report.js'));
});

test('趋势预测报告内联日线图表与情景，转义脚本结束符并拒绝覆盖归档', async (context) => {
  const { dir } = createFixtureDir(context);
  const scenario = {
    observation: '走势',
    conditions: '条件',
    invalidation: '失效',
    checkAt: '收盘',
  };
  const data = {
    kind: 'forecast',
    symbol: '588170',
    name: '合成测试ETF',
    summary: '输入含 </script><script>alert(1)</script>',
    framework: 'synthetic',
    contextVersion: CONTEXT_VERSION,
    cutoff: '2026-11-27T15:00:00+08:00',
    generatedAt: '2026-11-27T16:00:00+08:00',
    forecast: {
      window: '合成期限',
      checkAt: '到期收盘',
      criterion: '相对基准',
      scenarios: { base: scenario, improved: scenario, worse: scenario },
      dailyChart: {
        caption: '合成样本',
        points: [
          { date: '2026-11-26', close: 1 },
          { date: '2026-11-27', close: 1.05 },
        ],
      },
    },
  };
  const input = join(dir, 'forecast.json');
  const output = join(dir, 'forecast.html');
  writeJson(input, data);
  await renderTrend(input, output);
  const html = readFileSync(output, 'utf8');
  assert.deepEqual(extractEmbeddedJson(html), data);
  assert.ok(!html.includes('<script>alert(1)'));
  assert.ok(!html.includes('./report.css') && !html.includes('./report.js'));
  writeJson(input, { ...data, summary: '另一个版本' });
  await assert.rejects(renderTrend(input, output), { code: 'EEXIST' });
  assert.equal(readFileSync(output, 'utf8'), html);
  assert.equal(
    readdirSync(dir).some((file) => file.startsWith('.report-')),
    false,
  );
});
