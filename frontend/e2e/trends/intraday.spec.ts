import { expect, test } from '@playwright/test';
import type { components } from '@/types/api.generated';
import { seedResearchData } from '../fixtures/research-data';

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
            ? [
                {
                  symbol,
                  source: '模拟报价',
                  quote_time: stamp,
                  fetched_at: stamp,
                  price: 1.234,
                  iopv: 1.23,
                  premium_pct: 0.3252,
                  bids: [],
                  asks: [],
                  bid_total_lots: null,
                  ask_total_lots: null,
                  order_book_imbalance_pct: null,
                },
              ]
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
  const prior: components['schemas']['IntradayReport'] = {
    symbol,
    trade_date: day,
    source: '模拟分钟',
    status: 'ready',
    gaps: [],
    evidence_mode: '事后重建',
    context_version: 'old',
    request_id: 'old-id',
    generated_at: stamp,
    cutoff: '10:00',
    windows: {},
    motion: [],
    flows: [],
    phases: [],
    profiles: [],
  };
  const sample: components['schemas']['TrendPeriod'] = {
    start: '13:03',
    end: '14:02',
    prior_minute: '13:02',
    p0: 1.1,
    close: 1.08,
    high: 1.11,
    high_at: '13:05',
    low: 1.02,
    low_at: '13:50',
    change_bp: -181.82,
    buy_cny: 2e8,
    sell_cny: 4e8,
    bp_per_100m_cny: -30.3,
    buy_bp_per_100m_cny: -90.91,
    sell_bp_per_100m_cny: 45.45,
  };
  const current: components['schemas']['IntradayReport'] = {
    ...prior,
    request_id: 'new-id',
    cutoff: '14:02',
    windows: {
      '60m': {
        status: 'ready',
        current: { volume_shares: 123e6, missing: [] },
        periods: {},
        samples: {},
      },
    },
    trend: {
      previous_day: '2026-08-07',
      previous_close: 1,
      previous_gap: null,
      half_minutes: 62,
      expansions: [],
      periods: {
        since_open: {
          ...sample,
          start: '09:31',
          open: 1,
          p0: 1,
          prior_minute: null,
          from_previous_pct: 8,
          change_bp: 800,
          buy_gap: '方向成交额为零',
          buy_bp_per_100m_cny: null,
          buy_cny: 0,
        },
        '60m': sample,
        quarter_1: { ...sample, end: '13:17' },
        quarter_2: { ...sample, start: '13:18', end: '13:32' },
        quarter_3: { ...sample, start: '13:33', end: '13:47' },
        quarter_4: { ...sample, start: '13:48' },
      },
      path: [
        { minute: '09:31', high: 1.02, low: 1, close: 1.01, vwap: 1.002 },
        { minute: '13:01', close: 1.08, vwap: 1.045 },
        { minute: '14:02', close: 1.08, vwap: 1.06 },
      ],
    },
  };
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
  const prior: components['schemas']['IntradayReport'] = {
    symbol,
    trade_date: day,
    source: '模拟分钟',
    status: 'ready',
    gaps: [],
    evidence_mode: '事后重建',
    context_version: 'old',
    request_id: 'old-id',
    generated_at: stamp,
    cutoff: '10:00',
    windows: {},
    motion: [],
    flows: [],
    phases: [],
    profiles: [],
  };

  const report = { ...prior, cutoff: '10:15' };
  let release: () => void = () => {};
  const blocked = new Promise<void>((resolve) => {
    release = resolve;
  });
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
        quotes: [
          {
            symbol,
            source: '模拟',
            quote_time: stamp,
            fetched_at: stamp,
            price: 1.234,
            bids: [],
            asks: [],
            iopv: null,
            premium_pct: null,
            order_book_imbalance_pct: null,
            bid_total_lots: null,
            ask_total_lots: null,
          },
        ],
      },
    });
  });
  let finishRefresh: () => void = () => {};
  const refreshing = new Promise<void>((resolve) => {
    finishRefresh = resolve;
  });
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
  await expect.poll(() => refreshes).toEqual([false, true]);
  await page.getByLabel('截止分钟').fill('10:20');
  finishRefresh();
  await expect.poll(() => reads).toBe(3);
  await expect(page.getByText(/10:20:00 无快照/)).toBeVisible();
  await expect(page.getByText('市价 1.234 元')).toHaveCount(0);
  await expect(page.getByText(/该时点暂无本地指标/)).toBeVisible();
});
