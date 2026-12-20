import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { symlink } from 'node:fs/promises';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { applyEvidence } from '../../../scripts/reports/volume-price/evidence.mjs';
import { publishClose } from '../../../scripts/reports/volume-price/publish-close.mjs';
import { renderReportFile } from '../../../scripts/reports/volume-price/render-report.mjs';
import {
  CONTEXT_VERSION,
  createFixtureDir,
  writeJson,
  buildEvidence,
  extractEmbeddedJson,
  prepareDirs,
} from '../fixtures.mjs';

async function closeArchive(context) {
  const fixture = createFixtureDir(context);
  await prepareDirs(fixture);
  const { workDir, distDir } = fixture;
  const input = join(workDir, 'input.json');
  const output = join(workDir, 'report.html');
  const main = join(workDir, 'evidence.json');
  const supplement = join(workDir, 'supplemental-evidence.json');
  const data = {
    symbol: '588710',
    name: '合成ETF',
    tradeDate: '2026-11-27',
    session: 'close',
    cutoff: '15:00',
    contextVersion: CONTEXT_VERSION,
  };
  function refresh(id) {
    const evidence = buildEvidence({
      slot: 'close',
      cutoff: '15:00',
      minutes: ['09:31', '14:57', '15:00'],
      extra: { request_id: id, session_breakdown: { segments: {} } },
    });
    writeJson(main, evidence);
    writeJson(supplement, {
      ...evidence.binding,
      evidence_request_id: id,
      quote_snapshot: {
        status: 'ready',
        parsed: { symbol: data.symbol, quote_time: '20261127160000', prev_close: 1 },
      },
    });
    writeJson(input, { ...data, evidenceRequestId: id, summary: id });
  }
  refresh('first');
  return {
    workDir,
    distDir,
    input,
    output,
    main,
    supplement,
    data,
    refresh,
    render: () => renderReportFile(input, output, { distDir }),
  };
}

test('日终重采后，旧报告引用的主证据与补充附件仍为原始字节', async (context) => {
  const fixture = await closeArchive(context);
  const { workDir, main, supplement, output } = fixture;
  const originals = [main, supplement].map((path) => readFileSync(path));
  await fixture.render();
  const first = extractEmbeddedJson(readFileSync(output, 'utf8'));
  fixture.refresh('second');
  assert.match(first.evidenceSnapshot, /^[a-f0-9]{64}$/);
  const snapshots = join(workDir, 'evidence', first.evidenceSnapshot);
  assert.deepEqual(readFileSync(join(snapshots, 'evidence.json')), originals[0]);
  assert.deepEqual(readFileSync(join(snapshots, 'supplemental-evidence.json')), originals[1]);
  await fixture.render();
  const second = extractEmbeddedJson(readFileSync(output, 'utf8'));
  assert.notEqual(second.evidenceSnapshot, first.evidenceSnapshot);
  assert.deepEqual(readFileSync(join(snapshots, 'evidence.json')), originals[0]);
});

test('日终发布只解析父目录，替换报告链接时不改写链接指向的文件', async (context) => {
  const fixture = await closeArchive(context);
  const other = join(fixture.workDir, 'other.html');
  writeFileSync(other, 'keep');
  await symlink(other, fixture.output);
  await fixture.render();
  assert.equal(readFileSync(other, 'utf8'), 'keep');
  const report = extractEmbeddedJson(readFileSync(fixture.output, 'utf8'));
  assert.equal(report.evidenceRequestId, 'first');
});

test('输出路径缺少文件名时，不进入证据读取和发布流程', async (context) => {
  const fixture = await closeArchive(context);
  writeFileSync(fixture.main, 'invalid JSON');
  for (const suffix of ['/', '/.', '/..']) {
    await assert.rejects(
      renderReportFile(fixture.input, fixture.workDir + suffix, { distDir: fixture.distDir }),
      /报告文件名/,
    );
  }
});

test('过期或缺失的指定请求不能替换新日终报告，CLI 返回失败', async (context) => {
  const fixture = await closeArchive(context);
  const stale = readFileSync(fixture.input);
  fixture.refresh('second');
  await fixture.render();
  const current = readFileSync(fixture.output);
  writeFileSync(fixture.input, stale);
  await assert.rejects(fixture.render(), /主证据/);
  assert.deepEqual(readFileSync(fixture.output), current);
  rmSync(fixture.main);
  const cli = fileURLToPath(
    new URL('../../../scripts/reports/volume-price/render-report.mjs', import.meta.url),
  );
  assert.throws(
    () => execFileSync(process.execPath, [cli, fixture.input, fixture.output], { stdio: 'pipe' }),
    (error) => error.status === 1 && error.stderr.toString().includes('未找到指定请求的主证据'),
  );
  assert.deepEqual(readFileSync(fixture.output), current);
});

test('日终渲染后至发布前主证据变化、附件变化或晚到均拒绝替换', async (context) => {
  const fixture = await closeArchive(context);
  await fixture.render();
  const current = readFileSync(fixture.output);
  const temporary = join(fixture.workDir, 'staging.html');
  writeFileSync(temporary, 'outdated');
  for (const change of ['main', 'extra', 'late']) {
    fixture.refresh('first');
    if (change === 'late') rmSync(fixture.supplement);
    const publication = await applyEvidence({ ...fixture.data }, fixture.workDir);
    if (change === 'main') fixture.refresh('second');
    else writeJson(fixture.supplement, { evidence_request_id: 'first', changed: true });
    await assert.rejects(publishClose(temporary, fixture.output, publication), /渲染期间/);
    assert.deepEqual(readFileSync(fixture.output), current);
  }
});

test('同请求补采后保留两份证据快照，已有副本损坏时不覆盖报告', async (context) => {
  const fixture = await closeArchive(context);
  const initial = await fixture.render();
  const oldDir = join(fixture.workDir, 'evidence', initial.evidenceSnapshot);
  const original = readFileSync(join(oldDir, 'supplemental-evidence.json'));
  const supplement = JSON.parse(original);
  supplement.quote_snapshot.parsed.prev_close = 2;
  writeJson(fixture.supplement, supplement);
  const updated = await fixture.render();
  assert.notEqual(updated.evidenceSnapshot, initial.evidenceSnapshot);
  assert.deepEqual(readFileSync(join(oldDir, 'supplemental-evidence.json')), original);
  const current = readFileSync(fixture.output);
  const copy = join(fixture.workDir, 'evidence', updated.evidenceSnapshot, 'evidence.json');
  writeFileSync(copy, 'corrupt');
  await assert.rejects(fixture.render(), /副本校验失败/);
  assert.equal(readFileSync(copy, 'utf8'), 'corrupt');
  assert.deepEqual(readFileSync(fixture.output), current);
  assert.equal(
    readdirSync(fixture.workDir).some((name) => name.startsWith('.report-')),
    false,
  );
});

test('错绑的日终附件不进入报告副本，无绑定的手填报告不能覆盖归档', async (context) => {
  const fixture = await closeArchive(context);
  writeJson(fixture.supplement, { evidence_request_id: 'other' });
  const data = await fixture.render();
  assert.equal(data.hasSupplementalSnapshot, false);
  assert.deepEqual(readdirSync(join(fixture.workDir, 'evidence', data.evidenceSnapshot)), [
    'evidence.json',
  ]);
  const current = readFileSync(fixture.output);
  writeJson(fixture.input, {
    ...fixture.data,
    contextVersion: undefined,
    evidenceMatched: true,
    evidenceSnapshot: 'fake',
  });
  await assert.rejects(fixture.render(), { code: 'EEXIST' });
  assert.deepEqual(readFileSync(fixture.output), current);
  const manual = await renderReportFile(fixture.input, join(fixture.workDir, 'manual.html'), {
    distDir: fixture.distDir,
  });
  assert.equal(manual.evidenceMatched, false);
  assert.equal(manual.evidenceSnapshot, undefined);
});

test('量价输入结构错误时不生成 HTML，也不替换已匹配主证据的日终报告', async (context) => {
  const fixture = await closeArchive(context);
  await fixture.render();
  const original = readFileSync(fixture.output);
  const fresh = join(fixture.workDir, 'new.html');
  fixture.refresh('second');
  const valid = JSON.parse(readFileSync(fixture.input, 'utf8'));
  for (const [patch, field] of [
    [{ metrics: Array(4).fill({ label: '指标', value: '1' }) }, 'metrics'],
    [{ chart: { series: [] } }, 'chart.series'],
    [{ chart: { series: ['ETF', '指数', '第三条'] } }, 'chart.series'],
    [{ chart: { series: ['ETF', '指数'], priceUnits: ['元'] } }, 'chart.priceUnits'],
    [{ chart: { series: ['ETF'], priceUnits: ['股'] } }, 'chart.priceUnits'],
    [
      { chart: { series: ['ETF', '指数'], points: [{ time: '09:31', prices: [1] }] } },
      'points[0].prices',
    ],
    [
      { chart: { series: ['ETF'], points: [{ time: '09:31', returns: [0, 1] }] } },
      'points[0].returns',
    ],
    [{ chart: { points: [{ time: '09:31', returns: [0] }] } }, 'chart.series'],
    [{ sources: {} }, 'sources'],
    [{ sources: [null] }, 'sources[0]'],
    [{ sources: [{ label: '来源', url: 'javascript:alert(1)' }] }, 'sources[0].url'],
    [{ highlights: [null] }, 'highlights[0]'],
    [{ highlights: [{ text: {} }] }, 'highlights[0].text'],
    [{ metrics: {} }, 'metrics'],
    [{ metrics: [{ label: '价格', value: [] }] }, 'metrics[0].value'],
    [{ gaps: '缺口' }, 'gaps'],
    [{ summary: {} }, 'summary'],
    [{ leverage: { 融资: { judgment: {} } } }, 'leverage.融资.judgment'],
    [{ recentWindows: { windows: { '5m': { local_window: 5 } } } }, 'windows.5m.local_window'],
    [{ sessionBreakdown: { segments: [] } }, 'sessionBreakdown.segments'],
    [{ chart: { series: ['合成'], points: [null] } }, 'chart.points[0]'],
    [{ chart: { series: ['合成'], points: [{ time: '09:31', returns: ['1'] }] } }, 'returns[0]'],
  ]) {
    writeJson(fixture.input, { ...valid, ...patch });
    const invalid = (error) => error.message.includes(field);
    await assert.rejects(
      renderReportFile(fixture.input, fresh, { distDir: fixture.distDir }),
      invalid,
    );
    assert.ok(!readdirSync(fixture.workDir).includes('new.html'));
    await assert.rejects(fixture.render(), invalid);
    assert.deepEqual(readFileSync(fixture.output), original);
  }
  assert.equal(readdirSync(join(fixture.workDir, 'evidence')).length, 1);
});

test('补齐后再校验主证据和附件，不发布损坏的日终数据', async (context) => {
  const fixture = await closeArchive(context);
  await fixture.render();
  const original = readFileSync(fixture.output);
  fixture.refresh('second');
  const main = JSON.parse(readFileSync(fixture.main, 'utf8'));
  const bounds = { start_minute: '09:31', end_minute: '14:57' };
  const segment = { status: 'ready', ...bounds, previous_session: {} };
  main.session_breakdown.segments.full_day = segment;
  writeJson(fixture.main, main);
  await assert.rejects(fixture.render(), /segments\.full_day\.previous_session/);
  assert.deepEqual(readFileSync(fixture.output), original);
  segment.previous_session = null;
  writeJson(fixture.main, main);
  const extra = JSON.parse(readFileSync(fixture.supplement, 'utf8'));
  extra.session_breakdown = { full_day: { ...bounds, tdx_ticks: { buy: { amount_cny: 'bad' } } } };
  writeJson(fixture.supplement, extra);
  await assert.rejects(fixture.render(), /tdx_ticks\.buy\.amount_cny/);
  assert.deepEqual(readFileSync(fixture.output), original);
  assert.equal(readdirSync(join(fixture.workDir, 'evidence')).length, 1);
});

test('日终单位仅允许由唯一匹配证据补齐，冲突时不替换已发布报告', async (context) => {
  const fixture = await closeArchive(context);
  const chart = {
    series: ['588710 合成ETF', '000688 指数'],
    priceUnits: ['元'],
    points: [{ time: '09:31', prices: [1, 100], returns: [0, 0] }],
  };
  writeJson(fixture.input, { ...fixture.data, evidenceRequestId: 'first', chart });
  const result = await fixture.render();
  assert.deepEqual(result.chart.priceUnits, ['元', '点']);
  const previous = readFileSync(fixture.output);
  fixture.refresh('second');
  for (const override of [
    { priceUnits: ['元', '元'] },
    { series: ['588710', '上游未确认'] },
    { priceUnits: ['元', '点', '元'] },
  ]) {
    writeJson(fixture.input, {
      ...fixture.data,
      evidenceRequestId: 'second',
      chart: { ...chart, ...override },
    });
    await assert.rejects(fixture.render(), /priceUnits/);
    assert.deepEqual(readFileSync(fixture.output), previous);
  }
  assert.equal(readdirSync(join(fixture.workDir, 'evidence')).length, 1);
});
