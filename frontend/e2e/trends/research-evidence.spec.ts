import { expect, test } from '@playwright/test';
import { openCompletedResearch } from '../fixtures/target-research';
import { seedResearchData } from '../fixtures/research-data';

test.beforeAll(seedResearchData);

for (const [match, count, label] of [
  [true, 8, '一致 · 已比对 8 个价格'],
  [false, 4, '价格或交易日期不一致 · 已比对 4 个价格'],
  [false, 0, '无共同样本，无法核验'],
  [null, 0, '未核验'],
] as const) {
  test(`冻结资料显示同花顺核验结果：${label}`, async ({ page, request }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await openCompletedResearch(page, request, {
      hithink: {
        nav_date: '2026-06-04',
        unit_nav: '1.2340',
        adj_nav: null,
        nav_fetched_at: '2026-06-05T10:00:00+08:00',
        daily_fetched_at: null,
        window: match === null ? null : ['2026-06-04', '2026-06-05'],
        compared_prices: count,
        prices_match: match,
      },
    });
    const summary = page.getByRole('region', { name: '同花顺补充证据' });
    await expect(summary.getByText(label, { exact: true })).toBeVisible();
    await expect(summary.getByText('2026-06-04', { exact: true })).toBeVisible();
    await expect(summary).toContainText('1.2340 / 未记录');
    expect(await summary.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
    if (match === true) {
      await page.getByRole('button', { name: '更新行情', exact: true }).click();
      await expect(page.getByText('515880：已复用本地有效行情', { exact: true })).toBeVisible();
      await expect(summary.getByText(label, { exact: true })).toBeVisible();
      await expect(summary).toContainText('1.2340 / 未记录');
    }
  });
}
