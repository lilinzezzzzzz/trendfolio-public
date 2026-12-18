import { execFileSync } from 'node:child_process';
import { readFile, writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { test, expect } from '@playwright/test';

test('趋势预测和到期复核直接内联静态模板，离线显示各自内容', async ({ page }, testInfo) => {
  const input = testInfo.outputPath('input.json');
  const base = {
    symbol: '588710',
    name: '合成测试ETF',
    summary: '合成摘要',
    framework: 'synthetic',
    contextVersion: 'v1',
    cutoff: '2026-11-27T15:00:00+08:00',
    generatedAt: '2026-11-27T16:00:00+08:00',
  };
  const scenario = {
    observation: '合成观察',
    conditions: '条件',
    invalidation: '失效',
    checkAt: '收盘',
  };
  const errors: Error[] = [];
  page.on('pageerror', (error) => errors.push(error));
  async function openReport(kind: string, content: object) {
    const output = testInfo.outputPath(kind + '.html');
    await writeFile(input, JSON.stringify({ ...base, kind, [kind]: content }));
    execFileSync(process.execPath, [
      'scripts/reports/trend-forecast/render-report.mjs',
      input,
      output,
    ]);
    expect(await readFile(output, 'utf8')).not.toMatch(/<script src=|<link rel="stylesheet"/);
    await page.goto(pathToFileURL(output).href);
    await expect(page.getByText('合成摘要')).toBeVisible();
  }
  await openReport('forecast', {
    window: '合成期限',
    checkAt: '到期收盘',
    criterion: '相对基准',
    scenarios: { base: scenario, improved: scenario, worse: scenario },
    dailyChart: {
      caption: '合成日线',
      points: [
        { date: '2026-11-26', close: 1 },
        { date: '2026-11-27', close: 1.05 },
      ],
    },
  });
  await expect(page).toHaveTitle(/趋势预测$/);
  await expect(page.getByText('合成观察', { exact: true })).toHaveCount(3);
  await expect(page.locator('canvas')).toBeVisible();
  await openReport('review', {
    stage: 'expiry',
    observedWindow: '测试区间',
    checks: [{ item: '合成指标', original: '持平', actual: '持平', verdict: '符合' }],
  });
  await expect(page).toHaveTitle(/预测到期验证$/);
  await expect(page.getByText('符合', { exact: true })).toBeVisible();
  await expect(page.locator('canvas')).toBeHidden();
  expect(errors).toEqual([]);
});
