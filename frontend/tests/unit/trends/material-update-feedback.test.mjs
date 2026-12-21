import assert from 'node:assert/strict';
import { test } from 'node:test';
import { materialUpdateFeedback } from '../../../src/features/data-center/material-update-feedback.ts';

function feedback({ ready = true, reused = false, errors = [], failures } = {}) {
  const symbol = '515880';
  return materialUpdateFeedback(
    {
      inventory: { materials: [{ symbol, analysis_ready: ready }] },
      collection: {
        errors,
        diagnostics: [
          { symbol: '588170', hithink_errors: { nav: '其他标的' } },
          { symbol, reused, hithink_errors: failures },
        ],
      },
    },
    symbol,
  );
}

test('补充诊断缺失、为空或仅其他标的失败时保持原成功语义', () => {
  for (const failures of [undefined, null, {}]) {
    assert.deepEqual(feedback({ failures }), { type: 'success', text: '行情已更新并保存在本地' });
    assert.deepEqual(feedback({ failures, reused: true }), {
      type: 'success',
      text: '已复用本地有效行情',
    });
  }
  assert.equal(feedback({ ready: false }).type, 'warning');
});
test('主行情更新或复用时保留各补充来源失败原因', () => {
  for (const reused of [true, false]) {
    const result = feedback({ reused, failures: { nav: '未披露', daily: '缺少样本' } });
    assert.equal(result.type, 'warning');
    assert.match(result.text, reused ? /已复用/ : /行情已更新/);
    assert.match(result.text, /同花顺.*净值.*未披露.*日线.*缺少样本/);
    assert.doesNotMatch(result.text, /其他标的/);
  }
});
test('主源错误和补充错误同时可见，不就绪提示不会被补取超时覆盖', () => {
  const failures = { timeout: '同花顺补取超时' };
  const result = feedback({ errors: ['主源失败'], failures });
  assert.equal(result.type, 'warning');
  assert.match(result.text, /主源失败.*补取超时/);
  assert.doesNotMatch(result.text, /行情已更新/);
  assert.match(feedback({ ready: false, failures }).text, /待核实.*补取超时/);
});
