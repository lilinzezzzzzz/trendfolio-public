import { expect, test } from '@playwright/test';
import type { components } from '@/types/api.generated';
import { seedResearchData } from '../fixtures/research-data';
import { quotePoint, archivedReport, trendReport } from '../fixtures/intraday';
import { deferred } from '../fixtures/deferred';

test.beforeAll(seedResearchData);

test('手动盘中回看按日期与截止隔离，缺口可重试，真实时点须单独选择', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const symbol = '515880';
  const day = '2026-08-10';
  const stamp = day + 'T10:15:09+08:00';
  let attempts = 0;
  await page.route('**/market/515880/intraday?*', (route) => {
    const date = new URL(route.request().url()).searchParams.get('trade_date');
    return route.fulfill({
      json: {
        symbol,
        trade_date: date,
        gaps: [],
        reports: [],
        quotes:
          date === day
            ? [{ ...quotePoint(symbol, stamp, '模拟报价'), iopv: 1.23, premium_pct: 0.3252 }]
            : [],
      },
    });
  });
  await page.route('**/market/515880/intraday/collect', (route) => {
    expect(route.request().postDataJSON()).toEqual({
      trade_date: day,
      cutoff: '10:15',
      refresh: false,
    });
    attempts++;
    if (attempts === 1)
      return route.fulfill({
        status: 504,
        json: { code: 'INTRADAY_TIMEOUT', message: '本次超时' },
      });
    const report: components['schemas']['IntradayReport'] = {
      symbol,
      trade_date: day,
      cutoff: '10:15',
      generated_at: stamp,
      context_version: 'test',
      request_id: 'example',
      source: '模拟分钟',
      status: 'partial',
      gaps: ['分笔样本不足'],
      evidence_mode: '事后重建',
      windows: {
        '5m': {
          status: 'partial',
          current: { volume_shares: 345000000, missing: [] },
          start_minute: '10:11',
          end_minute: '10:15',
          samples: {},
          periods: {},
        },
      },
      motion: [],
      phases: [],
      profiles: [{ days: 5, sessions: [], valid_count: 0, gaps: {} }],
      flows: [],
    };
    return route.fulfill({ json: report });
  });
  await page.goto('/targets/' + symbol);
  await page.getByText('盘中量价与历史回看', { exact: true }).click();
  await page.getByLabel('交易日', { exact: true }).fill(day);
  await page.getByLabel('截止分钟').fill('10:15');
  await expect(page.getByText(/10:15:00 无快照/)).toBeVisible();
  await expect(page.getByText('市价 1.234 元')).toHaveCount(0);
  await page.getByLabel(/实际报价时点/).selectOption(stamp);
  await expect(page.getByText('市价 1.234 元')).toBeVisible();
  expect(attempts).toBe(0);
  await page.getByRole('button', { name: '获取同窗指标' }).click();
  await page.getByRole('button', { name: '重试采集' }).click();
  await expect(page.getByText(/部分数据待核实 · 分笔样本不足/)).toBeVisible();
  await expect(page.getByRole('region', { name: '历史同窗成交量' })).toContainText('3.45');
  expect(await page.evaluate(() => document.body.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByLabel('截止分钟').fill('10:20');
  await expect(page.getByRole('region', { name: '历史同窗成交量' })).toHaveCount(0);
  await page.getByLabel('交易日', { exact: true }).fill('2026-08-11');
  await expect(page.getByText(/当日没有可核实/)).toBeVisible();
  expect(attempts).toBe(2);
});

test('日内回看显示 60 分钟四段与分侧推动，旧记录保留缺口', async ({ page }) => {
  const symbol = '515880';
  const day = '2026-08-10';
  const stamp = day + 'T14:02:00+08:00';
  const prior = archivedReport(symbol, day, stamp, '10:00');
  const current = trendReport(prior, '14:02');
  await page.route('**/market/515880/intraday?*', (route) => {
    const date = new URL(route.request().url()).searchParams.get('trade_date');
    return route.fulfill({
      json: {
        symbol,
        trade_date: date,
        gaps: [],
        quotes: [],
        reports: date === day ? [current, prior] : [],
      },
    });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/targets/' + symbol);
  await page.getByText('盘中量价与历史回看', { exact: true }).click();
  await page.getByLabel('交易日', { exact: true }).fill(day);
  const quarters = page.getByRole('region', { name: '最近60分钟四段明细' });
  await expect(quarters.getByRole('row')).toHaveCount(5);
  await expect(quarters).toContainText('13:03–13:17');
  const push = page.getByRole('region', { name: '买卖盘推动能力' });
  await expect(push).toContainText('-90.91');
  await expect(push).toContainText('45.45');
  await expect(push).toContainText('方向成交额为零');
  await page.getByLabel(/核对分钟/).selectOption('09:31');
  await expect(page.getByText(/累计 VWAP 1.00200/)).toBeVisible();
  expect(await page.evaluate(() => document.body.scrollWidth <= window.innerWidth)).toBe(true);
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(quarters).toContainText('-1.82%');
  const chart = page.getByLabel('连续竞价分钟收价、累计均价与成交量', { exact: true });
  await expect(chart).toBeVisible();
  await expect(page.getByRole('region', { name: '价格变化', exact: true })).toContainText('无前窗');
  await expect(page.getByText(/放量 · 高量缩量 · 基准 1.00 亿份 · 相对基准 2.30×/)).toBeVisible();
  await expect(page.getByRole('region', { name: '相邻主动成交' })).toContainText('33.33%');
  await expect(page.getByText('峰值价 POC 1.234 元', { exact: true })).toBeVisible();
  await page.getByText('分笔缺口', { exact: true }).click();
  await expect(page.getByText('2026-08-06 · 缺少分笔', { exact: true })).toBeVisible();
  await page.getByText('来源和证据版本', { exact: true }).click();
  await expect(page.getByText('主证据 new-id', { exact: true })).toBeVisible();
  await page.getByText('核对样本与缺口', { exact: true }).press('Enter');
  const windows = page.getByLabel(/查看窗口/);
  await expect(windows.locator('option')).toHaveText(['5m', '60m']);
  const samples = page.getByRole('region', { name: '同窗逐日样本' });
  await expect(samples).toContainText('13:59');
  await windows.selectOption('60m');
  await expect(samples).toContainText('1,234,567');
  await expect(samples).not.toContainText('13:59');
  await expect(page.getByLabel(/核对分钟/)).toHaveValue('09:31');
  await page.getByLabel(/本地回看/).selectOption('10:00');
  await expect(page.getByText(/旧版归档未记录/)).toBeVisible();
  await expect(quarters).toHaveCount(0);
  await expect(push).toHaveCount(0);
});

test('首次归档未返回时获取最新分钟，盘口和本地回看跟随新结果', async ({ page }) => {
  const symbol = '515880';
  const day = '2026-08-10';
  const stamp = day + 'T10:15:00+08:00';
  await page.clock.setFixedTime(new Date(stamp));
  const prior = archivedReport(symbol, day, stamp, '10:00');

  const report = { ...prior, cutoff: '10:15' };
  const { promise: blocked, release } = deferred();
  let reads = 0;
  await page.route('**/market/515880/intraday?*', async (route) => {
    const date = new URL(route.request().url()).searchParams.get('trade_date');
    const archive = { symbol, trade_date: date, gaps: [], quotes: [] };
    if (date !== day) return route.fulfill({ json: { ...archive, reports: [] } });
    if (++reads === 1) {
      await blocked;
      return route.fulfill({ json: { ...archive, reports: [prior] } });
    }
    return route.fulfill({
      json: {
        ...archive,
        reports: [report],
        quotes: [quotePoint(symbol, stamp, '模拟')],
      },
    });
  });
  const { promise: refreshing, release: finishRefresh } = deferred();
  const refreshes: boolean[] = [];
  await page.route('**/market/515880/intraday/collect', async (route) => {
    const input = route.request().postDataJSON();
    expect(input.cutoff).toBeNull();
    refreshes.push(input.refresh);
    if (input.refresh) await refreshing;
    return route.fulfill({ json: report });
  });
  await page.goto('/targets/' + symbol);
  await page.getByText('盘中量价与历史回看', { exact: true }).click();
  await page.getByRole('button', { name: '今天', exact: true }).click();
  await expect.poll(() => reads).toBe(1);
  try {
    await page.getByRole('button', { name: '获取最新分钟' }).click();
    await expect(page.getByLabel(/本地回看/)).toContainText('10:15');
  } finally {
    release();
  }
  await expect(page.getByText('市价 1.234 元')).toBeVisible();
  await page.getByRole('button', { name: '重新采集', exact: true }).click();
  try {
    await expect.poll(() => refreshes).toEqual([false, true]);
    await page.getByLabel('截止分钟').fill('10:20');
  } finally {
    finishRefresh();
  }
  await expect.poll(() => reads).toBe(3);
  await expect(page.getByText(/10:20:00 无快照/)).toBeVisible();
  await expect(page.getByText('市价 1.234 元')).toHaveCount(0);
  await expect(page.getByText(/该时点暂无本地指标/)).toBeVisible();
});

test('缺少 5m 窗口时逐日样本与首个可选窗口一致', async ({ page }) => {
  const symbol = '515880';
  const day = '2026-08-10';
  const report: components['schemas']['IntradayReport'] = {
    symbol,
    trade_date: day,
    cutoff: '10:00',
    source: '模拟分钟',
    status: 'partial',
    gaps: ['分钟缺口'],
    evidence_mode: '事后重建',
    generated_at: day + 'T10:00:00+08:00',
    request_id: 'partial',
    trend: {
      previous_day: '2026-08-07',
      previous_close: null,
      previous_gap: '待核实',
      half_minutes: 30,
      expansions: [],
      periods: {},
      path: [],
    },
    context_version: 'test',
    motion: [],
    flows: [],
    phases: [],
    profiles: [],
    windows: {
      '15m': {
        status: 'partial',
        periods: {},
        samples: { '2026-08-07': { missing: ['09:48'], reason: '模拟缺口' } },
      },
    },
  };
  await page.route('**/market/515880/intraday?*', (route) => {
    const date = new URL(route.request().url()).searchParams.get('trade_date');
    return route.fulfill({
      json: {
        symbol,
        trade_date: date,
        gaps: [],
        reports: date === day ? [report] : [],
        quotes: [],
      },
    });
  });
  await page.goto('/targets/' + symbol);
  await page.getByText('盘中量价与历史回看', { exact: true }).click();
  await page.getByLabel('交易日', { exact: true }).fill(day);
  await expect(page.getByText(/部分数据待核实 · 分钟缺口/)).toBeVisible();
  await expect(page.getByText(/当前半场仅 30 分钟/)).toBeVisible();
  await expect(page.getByRole('region', { name: '最近60分钟四段明细' })).toHaveCount(0);
  await page.getByText('核对样本与缺口', { exact: true }).click();
  await expect(page.getByLabel(/查看窗口/)).toHaveValue('15m');
  await expect(page.getByRole('region', { name: '同窗逐日样本' })).toContainText(
    '模拟缺口 · 09:48',
  );
});
