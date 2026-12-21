import assert from 'node:assert/strict';
import { test } from 'node:test';
import { strategyExport } from '../../../src/features/strategies/strategy-export.ts';

const content = '# 策略\n\n收益率 5% & ? # + / 中文';
const current = { saved: { id: 'daily', revision: 5 }, dirty: false, history: null, content };
test('已存版本、历史版本和草稿保留原文件名与 Markdown 正文', () => {
  for (const [changes, filename, body] of [
    [{}, 'daily-v5.md', content],
    [{ history: 3, dirty: true }, 'daily-3.md', content],
    [{ dirty: true }, 'daily-draft.md', '> 未保存草稿\n\n' + content],
    [{ saved: undefined, dirty: true }, 'strategy-draft.md', '> 未保存草稿\n\n' + content],
  ]) {
    const file = strategyExport({ ...current, ...changes });
    assert.equal(file.download, filename);
    assert.equal(file.href, 'data:text/markdown;charset=utf-8,' + encodeURIComponent(body));
  }
});
test('空文档或历史内容尚未加载时不提供下载', () => {
  assert.equal(strategyExport({ ...current, content: '' }), null);
  assert.equal(strategyExport({ ...current, history: 1, content: undefined }), null);
});
