import assert from 'node:assert/strict';
import { existsSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import config from '../../../vite.report.config.ts';
import { reportArtifacts } from '../../../scripts/reports/volume-price/artifacts.ts';
import { renderReportFile } from '../../../scripts/reports/volume-price/render-report.mjs';
import { createFixtureDir, prepareDirs, writeJson } from '../fixtures.mjs';

test('量价构建保留公开目录、IIFE 脚本和独立样式文件名', () => {
  const { outDir, lib, cssCodeSplit } = config.build;
  assert.equal(outDir, 'dist-report');
  assert.equal(cssCodeSplit, false);
  assert.deepEqual(lib.formats, ['iife']);
  assert.equal(lib.fileName('iife'), 'volume-price-report.iife.js');
  assert.equal(lib.cssFileName + '.css', 'volume-price-report.css');
  assert.equal(outDir, reportArtifacts.directory);
  assert.equal(lib.fileName('iife'), reportArtifacts.script);
  assert.equal(lib.cssFileName + '.css', reportArtifacts.stylesheet);
});

for (const file of ['volume-price-report.css', 'volume-price-report.iife.js']) {
  test(`缺少 ${file} 时外链和内联模式均拒绝生成不完整报告`, async (context) => {
    const fixture = createFixtureDir(context);
    await prepareDirs(fixture);
    const { distDir, workDir } = fixture;
    rmSync(join(distDir, file));
    const input = join(workDir, 'input.json');
    const output = join(workDir, 'report.html');
    writeJson(input, {
      symbol: '588710',
      name: '合成',
      tradeDate: '2026-11-27',
      session: 'midday',
      cutoff: '11:30',
    });
    for (const inline of [false, true]) {
      await assert.rejects(
        renderReportFile(input, output, { distDir, inline }),
        /frontend\/dist-report\/.*build:report/,
      );
      assert.equal(existsSync(output), false);
    }
  });
}
