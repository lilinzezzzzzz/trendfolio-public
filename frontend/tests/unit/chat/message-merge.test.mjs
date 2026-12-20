import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  applyStreamUpdate,
  indexHistory,
  mergeMessages,
} from '../../../src/features/chat/message-merge.ts';

const question = { id: 'q', role: 'user', text: '合成提问' };
const reply = { id: 'r', role: 'assistant', text: '已保存回复' };
const preview = { ...reply, text: '临时预览' };

test('历史从早到晚排列，保留页内顺序，重叠消息以较新页为准且不修改缓存', () => {
  const first = { ...question, id: 'first', text: '首条' };
  const pages = [
    { messages: [question, reply] },
    { messages: [first, { ...question, text: '旧副本' }] },
  ];
  const before = globalThis.structuredClone(pages);
  const history = indexHistory(pages);
  assert.deepEqual(mergeMessages(history, []), [first, question, reply]);
  assert.deepEqual(pages, before);
});

test('同 ID 的历史消息覆盖流式预览，仍在生成的其他消息按原顺序追加', () => {
  const later = { ...reply, id: 'later' };
  const live = [question, preview, later];
  assert.deepEqual(mergeMessages(indexHistory(undefined), live), live);
  const saved = indexHistory([{ messages: [question, reply] }]);
  assert.deepEqual(mergeMessages(saved, live), [question, reply, later]);
  assert.deepEqual(mergeMessages(saved, [preview]), [question, reply]);
  assert.equal(live[1].text, '临时预览');
});

test('旧版流按消息 ID 合并交错增量，完整消息原位替换，先前快照不变', () => {
  const start = applyStreamUpdate([], { type: 'message', message: question });
  const partial = applyStreamUpdate(start, { type: 'delta', message_id: 'r', text: '第' });
  const other = applyStreamUpdate(partial, { type: 'delta', message_id: 'extra', text: '其他' });
  const joined = applyStreamUpdate(other, { type: 'delta', message_id: 'r', text: '一段' });
  const final = applyStreamUpdate(joined, { type: 'message', message: reply });
  assert.equal(partial[1].text, '第');
  assert.equal(joined[1].text, '第一段');
  assert.deepEqual(final, [question, reply, { id: 'extra', role: 'assistant', text: '其他' }]);
  assert.equal(final[0], question);
  assert.equal(final[2], other[2]);
});
