import { execFileSync } from 'node:child_process';
import { cp, readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { expect, test } from '@playwright/test';

test('真实离线报告兼容手填图表，损坏的历史 JSON 显示可读提示', async ({ page }, testInfo) => {
  // 在测试输出目录构建并调用复制的 CLI，避免读取用户报告或依赖已有 dist-report。
  const root = testInfo.outputPath('frontend');
  const scripts = join(root, 'scripts/reports');
  await cp('scripts/reports', scripts, { recursive: true });
  execFileSync('pnpm', ['run', 'build:report', '--outDir', join(root, 'dist-report')], {
    stdio: 'pipe',
  });
  const input = join(root, 'input.json');
  const data = {
    symbol: '588710',
    name: '合成测试ETF',
    session: 'intraday',
    tradeDate: '2026-11-27',
    cutoff: '10:00',
    chart: {
      series: ['标的'],
      points: [
        { time: '09:31', returns: [null] },
        { time: '10:00', returns: [1] },
      ],
    },
    highlights: ['合成摘要'],
    sources: [],
  };
  await writeFile(input, JSON.stringify(data));
  const errors: Error[] = [];
  page.on('pageerror', (error) => errors.push(error));
  for (const mode of ['linked', 'inline']) {
    const output = join(root, mode + '.html');
    execFileSync(process.execPath, [
      join(scripts, 'volume-price/render-report.mjs'),
      ...(mode === 'inline' ? ['--inline'] : []),
      input,
      output,
    ]);
    const url = pathToFileURL(output).href;
    await page.goto(url);
    await expect(page.getByText('合成摘要')).toBeVisible();
    await expect(page.locator('canvas').first()).toBeVisible();
    const html = await readFile(output, 'utf8');
    const sources = [
      { label: '正常来源', url: 'https://example.invalid/source' },
      { label: '旧链接', url: 'http://example.invalid' },
      { label: '危险链接', url: 'javascript:alert(1)' },
      null,
    ];
    await writeFile(output, html.replace('"sources":[]', '"sources":' + JSON.stringify(sources)));
    await page.reload();
    await expect(page.getByText('合成摘要')).toBeVisible();
    await expect(page.getByText(/已隐藏 3 条/)).toBeVisible();
    await expect(page.getByRole('link', { name: '正常来源' })).toHaveAttribute(
      'href',
      sources[0]!.url,
    );
    await expect(page.locator('a[href^="http:"],a[href^="javascript:"]')).toHaveCount(0);
    await writeFile(output, html.replace('"tradeDate":"2026-11-27"', '"tradeDate":"2026-02-31"'));
    await page.reload();
    await expect(page.getByText(/report\.tradeDate/)).toBeVisible();
    await expect(page.getByText('合成摘要')).toHaveCount(0);
    await writeFile(output, html.replace('"sources":[]', '"sources":{}'));
    await page.reload();
    await expect(page.getByText('报告数据无法读取')).toBeVisible();
    await expect(page.getByText(/report\.sources/)).toBeVisible();
    await writeFile(output, html.replace('"sources":[]', '"sources":'));
    await page.reload();
    await expect(page.getByText('请核对嵌入的 JSON 数据格式。')).toBeVisible();
  }
  expect(errors).toEqual([]);
});
