import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { cp, mkdir, symlink } from 'node:fs/promises';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { reportArtifacts } from '../../../scripts/reports/volume-price/artifacts.ts';

import {
  CONTEXT_VERSION,
  createFixtureDir,
  writeJson,
  buildEvidence,
  extractEmbeddedJson,
  prepareDirs,
} from '../fixtures.mjs';

async function reportProject(context) {
  const fixture = createFixtureDir(context);
  const project = join(fixture.dir, 'nested', 'repo');
  fixture.distDir = join(project, 'frontend', reportArtifacts.directory);
  fixture.workDir = join(project, 'work');
  await prepareDirs(fixture);
  for (const directory of ['scripts/reports', 'contracts/volume-price']) {
    await cp(
      new URL(`../../../${directory}`, import.meta.url),
      join(project, 'frontend', directory),
      {
        recursive: true,
      },
    );
  }
  return {
    ...fixture,
    project,
    renderer: 'frontend/scripts/reports/volume-price/render-report.mjs',
  };
}

test('量价报告命令从前端脚本目录定位默认构建产物', async (context) => {
  const fixture = await reportProject(context);
  const { project, renderer } = fixture;
  // 用不同深度的目录别名启动，报告从实际归档位置打开时也必须能加载资源。
  const alias = join(fixture.dir, 'project');
  await symlink(project, alias, 'dir');
  writeJson(join(fixture.workDir, 'input.json'), {
    symbol: '588170',
    name: '合成测试ETF',
    session: 'midday',
    tradeDate: '2026-11-27',
    cutoff: '11:30',
  });
  const output = join(alias, 'work', 'report.html');
  execFileSync(process.execPath, [join(alias, renderer), 'input.json', output], {
    cwd: fixture.workDir,
  });
  const html = readFileSync(join(fixture.workDir, 'report.html'), 'utf8');
  assert.ok(html.includes('href="../frontend/dist-report/volume-price-report.css"'));
  assert.ok(html.includes('src="../frontend/dist-report/volume-price-report.iife.js"'));
});

async function closeReportProject(context) {
  const fixture = await reportProject(context);
  await symlink(
    fileURLToPath(new URL('../../../../backend/', import.meta.url)),
    join(fixture.project, 'backend'),
    'dir',
  );
  return fixture;
}

test('日终入口切换到后端目录前固定外部工作目录的相对路径', async (context) => {
  const { project, renderer, workDir } = await closeReportProject(context);
  const archive = join(workDir, '日终 报告');
  await mkdir(archive);
  const evidence = buildEvidence({
    slot: 'close',
    cutoff: '15:00',
    minutes: ['09:31', '14:57', '15:00'],
  });
  writeJson(join(archive, 'evidence.json'), evidence);
  writeJson(join(workDir, 'input.json'), {
    symbol: evidence.binding.symbol,
    name: '合成测试ETF',
    session: 'close',
    tradeDate: evidence.binding.trade_date,
    cutoff: '15:00',
    contextVersion: CONTEXT_VERSION,
    evidenceRequestId: evidence.request_id,
  });
  execFileSync(process.execPath, [join(project, renderer), 'input.json', '日终 报告/report.html'], {
    cwd: workDir,
  });
  const report = extractEmbeddedJson(readFileSync(join(archive, 'report.html'), 'utf8'));
  const snapshot = join(archive, 'evidence', report.evidenceSnapshot, 'evidence.json');
  assert.deepEqual(readFileSync(snapshot), readFileSync(join(archive, 'evidence.json')));
});

test('符号链接后的 .. 按真实父目录读取证据、加锁和替换日终报告', async (context) => {
  const { project, renderer, workDir } = await closeReportProject(context);
  const archive = join(workDir, '真实 归档');
  await mkdir(join(archive, 'nested'), { recursive: true });
  await symlink(join(archive, 'nested'), join(workDir, 'alias'), 'dir');
  const evidence = buildEvidence({
    slot: 'close',
    cutoff: '15:00',
    minutes: ['09:31', '14:57', '15:00'],
  });
  for (const [directory, id] of [
    [workDir, 'other'],
    [archive, 'target'],
  ]) {
    writeJson(join(directory, 'evidence.json'), { ...evidence, request_id: id });
    writeFileSync(join(directory, 'report.html'), id);
  }
  writeJson(join(workDir, 'input.json'), {
    symbol: evidence.binding.symbol,
    name: '合成测试ETF',
    session: 'close',
    tradeDate: evidence.binding.trade_date,
    cutoff: '15:00',
    contextVersion: CONTEXT_VERSION,
  });
  const untouched = readdirSync(workDir).sort();
  // 必须原样传递 ..，测试本身不能先用 path.join 折叠路径。
  for (const args of [[], ['--inline']]) {
    execFileSync(
      process.execPath,
      [join(project, renderer), ...args, 'input.json', 'alias/../report.html'],
      {
        cwd: workDir,
      },
    );
    assert.equal(readFileSync(join(workDir, 'report.html'), 'utf8'), 'other');
    assert.deepEqual(readdirSync(workDir).sort(), untouched);
    const html = readFileSync(join(archive, 'report.html'), 'utf8');
    const report = extractEmbeddedJson(html);
    assert.equal(report.evidenceRequestId, 'target');
    assert.ok(readdirSync(archive).includes('.archive.lock'));
    const copy = join(archive, 'evidence', report.evidenceSnapshot, 'evidence.json');
    assert.deepEqual(readFileSync(copy), readFileSync(join(archive, 'evidence.json')));
    if (args.length === 0) {
      assert.ok(html.includes('href="../../frontend/dist-report/volume-price-report.css"'));
      assert.ok(html.includes('src="../../frontend/dist-report/volume-price-report.iife.js"'));
    } else {
      assert.ok(html.includes('window.__ok = 1;'));
    }
  }
});

test('独立 CLI 对旧报告可读的例外仍严格校验，拒绝创建或覆盖文件', async (context) => {
  const { project, renderer, workDir } = await reportProject(context);
  const base = {
    symbol: '588710',
    name: '合成',
    session: 'intraday',
    tradeDate: '2026-11-27',
    cutoff: '10:00',
  };
  writeFileSync(join(workDir, 'existing.html'), '原报告');
  for (const [patch, reason] of [
    [{ recentWindows: null }, /report\.recentWindows/],
    [{ metrics: Array(4).fill({ label: '合成', value: '1' }) }, /report\.metrics/],
    [
      { chart: { series: ['标的'], priceUnits: [null], points: [{ time: '10:00', prices: [1] }] } },
      /report\.chart\.priceUnits/,
    ],
    [{ chart: { series: ['标的'], priceUnits: ['股'] } }, /report\.chart\.priceUnits\[0\]/],
  ]) {
    writeJson(join(workDir, 'input.json'), { ...base, ...patch });
    for (const output of ['new.html', 'existing.html']) {
      assert.throws(
        () =>
          execFileSync(process.execPath, [join(project, renderer), 'input.json', output], {
            cwd: workDir,
            stdio: 'pipe',
          }),
        reason,
      );
    }
    assert.deepEqual(readdirSync(workDir).sort(), ['existing.html', 'input.json']);
    assert.equal(readFileSync(join(workDir, 'existing.html'), 'utf8'), '原报告');
  }
});
