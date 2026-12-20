import { readFile } from 'node:fs/promises';
import { expect, test } from '@playwright/test';

test('从内置策略复制 Markdown，保存修订、导出历史并归档恢复', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto('/strategy');
  const create = page.getByRole('link', { name: '新建策略' });
  await create.hover();
  await expect(page.getByRole('tooltip').filter({ hasText: '新建策略' })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: '名称', exact: true })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: '描述', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '刷新策略列表' })).toHaveCount(0);
  await expect(page.getByRole('columnheader', { name: '适用标的' })).toHaveCount(0);
  await page.getByRole('link', { name: '日线趋势分类' }).click();
  await expect(page.getByRole('heading', { name: '日线趋势分类', exact: true })).toHaveCount(1);
  await expect(page.getByRole('textbox', { name: 'Markdown 正文' })).toBeVisible();
  const actions = page
    .locator('.form-actions')
    .filter({ has: page.getByRole('button', { name: '保存策略' }) });
  await expect(actions).toHaveCSS('display', 'flex');
  await expect(actions).toHaveCSS('justify-content', 'flex-end');
  await expect(page.locator('.content-tabs .semi-tabs-content')).toHaveCSS(
    'padding-block-start',
    '16px',
  );
  const name = page.getByRole('textbox', { name: '名称', exact: true });
  const description = page.getByRole('textbox', { name: '描述', exact: true });
  await expect(name).toHaveJSProperty('readOnly', true);
  await expect(description).toHaveJSProperty('readOnly', true);
  await expect(name).toHaveJSProperty('tagName', 'TEXTAREA');
  await expect(description).toHaveJSProperty('tagName', 'TEXTAREA');
  const readonlyColor = await description.evaluate((element) => getComputedStyle(element).color);
  await expect(name).toHaveCSS('color', readonlyColor);
  const nameBounds = await name.boundingBox();
  const descriptionBounds = await description.boundingBox();
  expect(
    nameBounds && descriptionBounds && descriptionBounds.y >= nameBounds.y + nameBounds.height,
  ).toBe(true);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('link', { name: '复制为新策略' }).click();
  await expect(page.getByRole('form', { name: '新建策略' })).toBeVisible();
  await expect(page.getByRole('heading', { name: '新建策略' })).toBeVisible();
  await expect(page.getByLabel('适用标的')).toHaveCount(0);
  await expect(name).toHaveJSProperty('tagName', 'INPUT');
  await name.fill('合成 ETF 研究');
  const multilineDescription = '合成研究说明\n先核对成交量。';
  await description.fill(multilineDescription);
  await page.getByRole('textbox', { name: 'Markdown 正文' }).fill('# 合成规则\n\n先核对成交量。');
  const edit = page.getByRole('tab', { name: '编辑正文' });
  await edit.focus();
  await edit.press('ArrowRight');
  const preview = page.getByRole('tab', { name: '预览' });
  await expect(preview).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(preview).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('heading', { name: '合成规则' })).toBeVisible();
  await expect(page.getByRole('textbox', { name: 'Markdown 正文' })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByRole('button', { name: '保存策略' }).click();
  await expect(page.getByRole('heading', { name: '合成 ETF 研究', exact: true })).toBeVisible();
  await expect(description).toHaveValue(multilineDescription);
  await page.getByRole('textbox', { name: 'Markdown 正文' }).fill('# 第二版');
  await page.getByRole('button', { name: '保存策略' }).click();
  const version = page.getByRole('combobox', { name: '查看版本' });
  await expect(version).toContainText('当前 v2');
  await version.click();
  await page.getByRole('option', { name: 'v1', exact: true }).click();
  await expect(page.getByRole('heading', { name: '合成规则' })).toBeVisible();
  const download = page.waitForEvent('download');
  await page.getByRole('link', { name: '导出 Markdown' }).click();
  expect((await download).suggestedFilename()).toMatch(/1.md$/);
  await version.click();
  await page.getByRole('option', { name: '当前 v2', exact: true }).click();
  await page.getByRole('button', { name: '归档策略' }).click();
  await page.getByRole('button', { name: '恢复策略' }).click();
  await expect(page.getByRole('textbox', { name: 'Markdown 正文' })).toHaveValue('# 第二版');
});

test('内置预测文档可编辑和恢复默认，历史修订保留', async ({ page }) => {
  await page.goto('/strategy');
  await page.getByRole('link', { name: '60 日对数趋势外推', exact: true }).click();
  await expect(page.getByRole('heading', { name: '60 日对数趋势外推', exact: true })).toBeVisible();
  await expect(page.getByText('内置默认', { exact: true })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '名称', exact: true })).toHaveJSProperty(
    'readOnly',
    true,
  );
  await expect(page.getByRole('textbox', { name: '描述', exact: true })).toHaveJSProperty(
    'readOnly',
    true,
  );
  const markdown = page.getByRole('textbox', { name: 'Markdown 正文' });
  await expect(markdown).toHaveValue(/log-trend-0\.1\.0/);
  await markdown.fill('# 合成预测说明');
  await page.getByRole('button', { name: '保存策略' }).click();
  const version = page.getByRole('combobox', { name: '查看版本' });
  await expect(version).toContainText('当前 v2');
  await expect(page.getByRole('button', { name: '归档策略' })).toHaveCount(0);

  await page.getByRole('button', { name: '恢复默认', exact: true }).click();
  const restore = page.getByRole('dialog', { name: '恢复默认策略' });
  await expect(restore.getByRole('button', { name: '取消', exact: true })).toBeFocused();
  await restore.getByRole('button', { name: '确认恢复默认' }).click();
  await expect(markdown).toHaveValue(/log-trend-0\.1\.0/);
  await expect(version).toContainText('当前 v3');
  await version.click();
  await page.getByRole('option', { name: 'v2', exact: true }).click();
  await expect(page.getByRole('heading', { name: '合成预测说明' })).toBeVisible();
});

test('策略列表读取失败后可以重试', async ({ page }) => {
  await page.route(
    '**/api/v1/strategies',
    (route) => route.fulfill({ status: 400, json: { message: '读取策略失败' } }),
    { times: 1 },
  );
  await page.goto('/strategy');
  await expect(page.getByRole('alert')).toContainText('读取策略失败');
  await page.getByRole('button', { name: '重试读取策略' }).click();
  await expect(page.getByRole('link', { name: '日线趋势分类' })).toBeVisible();
  await expect(page.getByRole('button', { name: '重试读取策略' })).toHaveCount(0);
});

test('旧编辑版本保存冲突保留用户草稿', async ({ page, request }) => {
  const doc = { name: '合成并发策略', description: '并发回归', symbols: [], markdown: '初版' };
  const result = await request.post('/api/v1/strategies', {
    data: { ...doc, request_id: crypto.randomUUID() },
  });
  const saved = await result.json();
  await page.goto('/strategy/' + saved.id);
  await page.getByRole('textbox', { name: 'Markdown 正文' }).fill('本地草稿');
  expect(
    (
      await request.put('/api/v1/strategies/' + saved.id, {
        data: { ...doc, markdown: '另一编辑器的修订', expected_generation: 1 },
      })
    ).ok(),
  ).toBeTruthy();
  await page.getByRole('button', { name: '保存策略' }).click();
  await expect(page.getByRole('alert')).toContainText('策略已变化');
  await expect(page.getByRole('textbox', { name: 'Markdown 正文' })).toHaveValue('本地草稿');
  await page.getByRole('button', { name: '舍弃草稿并重新载入' }).click();
  await expect(page.getByRole('textbox', { name: 'Markdown 正文' })).toHaveValue(
    '另一编辑器的修订',
  );
});

test('双栏编辑与历史只读视图切换时保留当前草稿和导出标记', async ({ page, request }) => {
  const doc = {
    name: '合成草稿隔离',
    description: '初始说明',
    markdown: '# 合成草稿隔离\n\n## 已保存初版',
    symbols: [],
  };
  const created = await request.post('/api/v1/strategies', {
    data: { ...doc, request_id: crypto.randomUUID() },
  });
  expect(created.status()).toBe(201);
  const { id } = await created.json();
  const updated = await request.put('/api/v1/strategies/' + id, {
    data: { ...doc, expected_generation: 1, markdown: '# 当前保存版' },
  });
  expect(updated.ok()).toBeTruthy();
  await page.goto('/strategy/' + id);
  async function checkExport(filename: string, body: string) {
    const pending = page.waitForEvent('download');
    await page.getByRole('link', { name: '导出 Markdown' }).click();
    const file = await pending;
    expect(file.suggestedFilename()).toBe(filename);
    expect(await readFile(await file.path(), 'utf8')).toBe(body);
  }
  await checkExport(id + '-v2.md', '# 当前保存版');
  await page.getByRole('tab', { name: '双栏对照' }).click();
  const editor = page.getByRole('textbox', { name: 'Markdown 正文（分栏）' });
  const draft = '# 未保存的双栏草稿\n\n中文 5% & ? # + /';
  await editor.fill(draft);
  await checkExport(id + '-draft.md', '> 未保存草稿\n\n' + draft);
  await expect(page.getByRole('heading', { name: '未保存的双栏草稿' })).toBeVisible();
  const select = page.getByRole('combobox', { name: '查看版本' });
  const download = page.getByRole('link', { name: '导出 Markdown' });
  await expect(download).toHaveAttribute('download', /-draft\.md$/);
  await select.click();
  await page.getByRole('option', { name: 'v1', exact: true }).click();
  await expect(page.getByRole('heading', { name: '已保存初版' })).toBeVisible();
  await expect(page.getByRole('heading', { name: doc.name, exact: true })).toHaveCount(1);
  await expect(download).toHaveAttribute('download', /-1\.md$/);
  await checkExport(id + '-1.md', doc.markdown);
  await expect(page.getByRole('button', { name: '保存策略' })).toHaveCount(0);
  await select.click();
  await page.getByRole('option', { name: '当前 v2', exact: true }).click();
  await expect(page.getByRole('textbox', { name: 'Markdown 正文', exact: true })).toHaveValue(
    draft,
  );
  await expect(download).toHaveAttribute('download', /-draft\.md$/);
  await expect(page.getByRole('button', { name: '归档策略' })).toBeDisabled();
  await select.click();
  await page.getByRole('option', { name: 'v1', exact: true }).click();
  // 选中后立即复制，不能在下拉框关闭动画期间取到当前版本。
  await page.getByRole('link', { name: '复制为新策略' }).click();
  await expect(page.getByRole('textbox', { name: '名称', exact: true })).toHaveValue(
    doc.name + ' 副本',
  );
  await expect(page.getByRole('textbox', { name: 'Markdown 正文', exact: true })).toHaveValue(
    doc.markdown,
  );
  await checkExport('strategy-draft.md', '> 未保存草稿\n\n' + doc.markdown);
});

test('策略预览仅显示图片替代文本，宽表格可聚焦并在内部横向滚动', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const imageRequests: string[] = [];
  await page.route('**/synthetic-markdown.png', (route) => {
    imageRequests.push(route.request().url());
    return route.abort();
  });
  await page.goto('/strategy/new');
  await page
    .getByRole('textbox', { name: 'Markdown 正文' })
    .fill(
      [
        '# 合成策略预览',
        '',
        '![合成策略说明图](/synthetic-markdown.png)',
        '',
        '<img src="/synthetic-markdown.png" alt="原始图片">',
        '',
        '| 指标 | 备注 |',
        '| --- | --- |',
        '| 成交量 | ' + 'long_value'.repeat(40) + ' |',
      ].join('\n'),
    );
  await page.getByRole('tab', { name: '预览', exact: true }).click();
  const preview = page.getByRole('article');
  await expect(preview.getByRole('heading', { level: 2, name: '合成策略预览' })).toBeVisible();
  await expect(preview.getByText('合成策略说明图')).toBeVisible();
  await expect(preview.locator('img')).toHaveCount(0);
  expect(imageRequests).toEqual([]);
  const region = preview.getByRole('region', { name: '策略表格' });
  await expect(region.getByRole('columnheader')).toHaveText(['指标', '备注']);
  await expect(region.getByRole('cell').first()).toHaveCSS('padding-block-start', '8px');
  await expect(region).toHaveAttribute('tabindex', '0');
  await region.focus();
  await expect(region).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect.poll(() => region.evaluate((node) => node.scrollLeft)).toBeGreaterThan(0);
  expect(await preview.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
});
