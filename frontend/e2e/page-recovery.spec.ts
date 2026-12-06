import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';

const targetListChunk = /\/assets\/target-list-page-[^/]+\.js(?:\?.*)?$/;

async function simulateUpdatedHtml(page: Page, staleDocuments = false) {
  let initialDocument = true;
  const requests = { documents: 0, checks: 0 };
  await page.route(/^https?:\/\/[^/]+\/(?:\?.*)?$/, async (route) => {
    const navigation = route.request().isNavigationRequest();
    if (navigation) requests.documents += 1;
    else requests.checks += 1;
    const response = await route.fetch();
    if (navigation && (initialDocument || staleDocuments)) {
      initialDocument = false;
      await route.fulfill({ response });
      return;
    }
    const html = await response.text();
    // 同一合成构建用不同入口 URL 模拟升级，浏览器仍加载真实的生产构建文件。
    const updated = html.replace(/(\/assets\/index-[^"]+\.js)(")/, '$1?synthetic-build=updated$2');
    expect(updated).not.toBe(html);
    await route.fulfill({ response, body: updated });
  });
  return requests;
}

test('同版本页面模块缺失时显示恢复入口，重新加载后可继续访问', async ({ page }) => {
  let documents = 0;
  page.on('request', (request) => {
    if (request.resourceType() === 'document') documents += 1;
  });
  await page.goto('/strategy');
  await expect(page.getByRole('heading', { name: '策略中心', exact: true })).toBeVisible();
  await page.route(targetListChunk, (route) =>
    route.fulfill({ status: 404, contentType: 'text/plain', body: 'synthetic-missing-chunk' }),
  );
  await page
    .getByRole('navigation')
    .getByRole('link', { name: /标的中心/ })
    .click();
  const heading = page.getByRole('heading', { name: '页面暂时无法加载', exact: true });
  await expect(heading).toBeVisible();
  await expect(heading).toBeFocused();
  await expect(page.getByRole('navigation')).toBeVisible();
  await expect(page.getByText('Unexpected Application Error!', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '重新加载页面', exact: true })).toBeVisible();
  expect(documents).toBe(1);
  await page.screenshot({ path: test.info().outputPath('page-recovery.png'), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.unroute(targetListChunk);
  await page.keyboard.press('Tab');
  await expect(page.getByRole('button', { name: '重新加载页面', exact: true })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: '标的中心', exact: true })).toBeVisible();
  expect(documents).toBe(2);
});

test('检测到新入口后仅刷新一次并保留当前页面地址', async ({ page }) => {
  const html = await simulateUpdatedHtml(page);
  await page.route(targetListChunk, (route) => {
    // CSS 预加载可能让同一文档再次请求模块；只在真正刷新后恢复资源。
    return html.documents < 2
      ? route.fulfill({ status: 404, contentType: 'text/plain', body: 'synthetic-old-chunk' })
      : route.continue();
  });
  await page.goto('/?view=synthetic#context');
  await expect(page.getByRole('heading', { name: '标的中心', exact: true })).toBeVisible();
  expect(new URL(page.url()).pathname).toBe('/');
  expect(new URL(page.url()).search).toBe('?view=synthetic');
  expect(new URL(page.url()).hash).toBe('#context');
  expect(html.documents).toBe(2);
  expect(html.checks).toBe(1);
});

test('刷新后仍收到旧页面时保留错误页，不循环刷新', async ({ page }) => {
  const html = await simulateUpdatedHtml(page, true);
  await page.route(targetListChunk, (route) =>
    route.fulfill({ status: 404, contentType: 'text/plain', body: 'synthetic-broken-build' }),
  );
  await page.goto('/');
  await expect.poll(() => html.checks).toBe(2);
  await expect(page.getByRole('heading', { name: '页面暂时无法加载', exact: true })).toBeVisible();
  expect(html.documents).toBe(2);
  await expect(page.getByRole('button', { name: '重新加载页面', exact: true })).toBeVisible();
});

test('会话存储不可用时不自动刷新，仍提供恢复按钮', async ({ page }) => {
  const html = await simulateUpdatedHtml(page);
  await page.addInitScript(() => {
    Storage.prototype.setItem = () => {
      throw new DOMException('synthetic storage unavailable', 'SecurityError');
    };
  });
  await page.route(targetListChunk, (route) =>
    route.fulfill({ status: 404, contentType: 'text/plain', body: 'synthetic-missing-chunk' }),
  );
  await page.goto('/');
  await expect.poll(() => html.checks).toBe(1);
  await expect(page.getByRole('heading', { name: '页面暂时无法加载', exact: true })).toBeVisible();
  expect(html.documents).toBe(1);
  await expect(page.getByRole('button', { name: '重新加载页面', exact: true })).toBeVisible();
});

test('无法读取页面更新信息时不自动刷新', async ({ page }) => {
  let documents = 0;
  page.on('request', (request) => {
    if (request.resourceType() === 'document') documents += 1;
  });
  await page.goto('/strategy');
  await expect(page.getByRole('heading', { name: '策略中心', exact: true })).toBeVisible();
  await page.route(/^https?:\/\/[^/]+\/$/, (route) =>
    route.fulfill({ status: 503, contentType: 'text/plain', body: 'synthetic-unavailable' }),
  );
  await page.route(targetListChunk, (route) =>
    route.fulfill({ status: 404, contentType: 'text/plain', body: 'synthetic-missing-chunk' }),
  );
  await page
    .getByRole('navigation')
    .getByRole('link', { name: /标的中心/ })
    .click();
  await expect(page.getByRole('heading', { name: '页面暂时无法加载', exact: true })).toBeVisible();
  expect(documents).toBe(1);
});
