import { expect, test } from '@playwright/test';
import { openCompletedResearch } from '../fixtures/target-research';
import { seedResearchData } from '../fixtures/research-data';

test.beforeAll(seedResearchData);

test('返回材料准备前明确确认放弃未留档的预测', async ({ page, request }) => {
  const { conversationId } = await openCompletedResearch(page, request);
  await expect(page.getByRole('heading', { name: '冻结资料' })).toBeVisible();
  await expect(page.getByRole('region', { name: '同花顺补充证据' })).toHaveCount(0);
  const returnButton = page.getByRole('button', { name: '返回材料准备', exact: true });
  const archive = page.getByRole('button', { name: '确认并留档', exact: true });
  await expect(archive).toBeVisible();
  const openConversation = page.getByRole('link', { name: '在 Codex App 中打开' });
  await expect(openConversation).toHaveAttribute('href', `codex://threads/${conversationId}`);
  await expect(openConversation).toHaveClass(/semi-button-with-icon-only/);
  await expect(openConversation).toHaveText('');
  const openHint = page.getByRole('tooltip').filter({ hasText: '在 Codex App 中打开' });
  await expect(openHint).toBeHidden();
  await openConversation.hover();
  await expect(openHint).toBeVisible();
  await returnButton.click();
  const confirm = page.getByRole('dialog', { name: '放弃本次研究结果？' });
  const keep = confirm.getByRole('button', { name: '继续查看', exact: true });
  await expect(keep).toBeFocused();
  await keep.click();
  await expect(confirm).toBeHidden();
  await page.reload();
  await expect(archive).toBeVisible();

  await returnButton.click();
  await confirm.getByRole('button', { name: '放弃结果', exact: true }).click();
  await expect(page.getByRole('button', { name: '准备研究材料', exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('button', { name: '准备研究材料', exact: true })).toBeVisible();
  await expect(archive).toHaveCount(0);
});

test('笔记已入库且文件异常时需确认后从数据库重新导出', async ({ page, request }) => {
  const { taskId, evidence } = await openCompletedResearch(page, request, {
    noteExportPending: true,
  });
  const noteId = '44444444-4444-4444-8444-444444444444';
  const requests: string[] = [];
  await page.route(`**/api/v1/market/515880/agent-research/tasks/${taskId}/archive*`, (route) => {
    requests.push(new URL(route.request().url()).search);
    return route.fulfill({
      json: {
        note_id: noteId,
        created: false,
        context_version: evidence.context_version,
        evidence_version: evidence.evidence_version,
      },
    });
  });

  await expect(page.getByText('笔记已入库，本地文件需要重新导出。')).toBeVisible();
  await expect(page.getByRole('button', { name: '确认并留档', exact: true })).toHaveCount(0);
  const repair = page.getByRole('button', { name: '从数据库重新导出', exact: true });
  const confirm = page.getByRole('dialog', { name: '重新导出研究笔记？' });
  await repair.click();
  await confirm.getByRole('button', { name: /^取\s*消$/ }).click();
  await expect(confirm).toBeHidden();
  expect(requests).toEqual([]);

  await repair.click();
  await confirm.getByRole('button', { name: '确认重新导出', exact: true }).click();
  await expect(page.getByText('研究笔记已留档', { exact: true })).toBeVisible();
  await expect(page.getByText(noteId, { exact: true })).toBeVisible();
  await expect(repair).toHaveCount(0);
  expect(requests).toEqual(['?repair_export=true']);
});

test('重新导出遇到网络错误后仍可在原页面重试', async ({ page, request }) => {
  const { taskId, evidence } = await openCompletedResearch(page, request);
  const noteId = '44444444-4444-4444-8444-444444444444';
  const requests: string[] = [];
  await page.route(`**/api/v1/market/515880/agent-research/tasks/${taskId}/archive*`, (route) => {
    requests.push(new URL(route.request().url()).search);
    if (requests.length === 1) {
      return route.fulfill({
        status: 503,
        json: { code: 'TARGET_RESEARCH_NOTE_EXPORT_FAILED', message: '合成笔记导出失败' },
      });
    }
    if (requests.length === 2) return route.abort('failed');
    return route.fulfill({
      json: {
        note_id: noteId,
        created: false,
        context_version: evidence.context_version,
        evidence_version: evidence.evidence_version,
      },
    });
  });

  const archive = page.getByRole('button', { name: '确认并留档', exact: true });
  const repair = page.getByRole('button', { name: '从数据库重新导出', exact: true });
  const confirm = page
    .getByRole('dialog', { name: '重新导出研究笔记？' })
    .getByRole('button', { name: '确认重新导出', exact: true });

  await archive.click();
  await expect(page.getByRole('alert').filter({ hasText: '合成笔记导出失败' })).toBeVisible();
  await repair.click();
  await confirm.click();
  await expect(page.getByRole('alert').filter({ hasText: '无法连接后端' })).toBeVisible();
  await expect(repair).toBeVisible();
  await expect(repair).toBeEnabled();
  await expect(archive).toHaveCount(0);

  await repair.click();
  await confirm.click();
  await expect(page.getByText('研究笔记已留档', { exact: true })).toBeVisible();
  await expect(page.getByText(noteId, { exact: true })).toBeVisible();
  await expect(repair).toHaveCount(0);
  expect(requests).toEqual(['', '?repair_export=true', '?repair_export=true']);
});
