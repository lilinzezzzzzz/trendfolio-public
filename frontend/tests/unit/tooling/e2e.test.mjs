import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';
import { buildFrontend } from '../../../scripts/e2e/build.mjs';
import { playwrightSettings } from '../../../scripts/e2e/playwright.mjs';
import { createRunner } from '../../../scripts/e2e/process.mjs';
import { seedDatabase, syntheticBaseline } from '../../../scripts/e2e/seed.mjs';
import { configureService, isolatedSettings } from '../../../scripts/e2e/workspace.mjs';

const testing = { host: '127.0.0.1', command_timeout_seconds: 5, termination_grace_seconds: 0.1 };
async function workspace(context) {
  const workDir = await mkdtemp(join(tmpdir(), 'agent-task.'));
  context.after(() => rm(workDir, { recursive: true, force: true }));
  return { workDir, configFile: join(workDir, 'app.toml') };
}

test('隔离设置不修改来源，也不将应用令牌和日常目录带入临时配置', () => {
  const source = {
    testing,
    security: { api_token: 'synthetic-token' },
    research: {
      storage: { workflow_dir: '/daily' },
      data: { sources: { hithink: { enabled: true } } },
    },
    logging: {},
    service: {},
    data_dir: '/daily',
  };
  const settings = isolatedSettings(source, '/work');
  assert.equal(source.research.data.sources.hithink.enabled, true);
  assert.equal(settings.research.data.sources.hithink.enabled, false);
  assert.equal(source.security.api_token, 'synthetic-token');
  assert.equal(source.research.storage.workflow_dir, '/daily');
  assert.equal(settings.security.api_token, '');
  assert.equal(settings.data_dir, '/work/data');
  assert.equal(settings.research.storage.workflow_dir, '/work/private/workflow');
  assert.equal(settings.frontend_dir, '/work/dist');
  assert.equal(settings.frontend_clean_output, false);
  assert.equal(settings.logging.directory, '/work/logs');
  assert.deepEqual(settings.allowed_hosts, [testing.host]);
});

test('测试服务使用临时端口、独立结果目录和同源健康检查，禁止复用旧服务', async (context) => {
  const dir = await workspace(context);
  const settings = { testing, service: {} };
  const baseURL = await configureService({ ...dir, settings });
  assert.ok(settings.service.port > 0);
  assert.equal(baseURL, 'http://127.0.0.1:' + settings.service.port);
  assert.deepEqual(settings.allowed_origins, [baseURL]);
  const config = playwrightSettings({ ...dir, settings }, baseURL);
  assert.equal(config.webServer.reuseExistingServer, false);
  assert.equal(config.webServer.cwd, dir.workDir);
  assert.equal(config.webServer.url, baseURL + '/api/health');
  assert.equal(config.use.baseURL, baseURL);
  assert.equal(config.outputDir, join(dir.workDir, 'results'));
  assert.equal(config.webServer.gracefulShutdown.timeout, 100);
});

test('类型检查失败后停止构建，生成的类型和配置均在临时目录', async (context) => {
  const dir = await workspace(context);
  const calls = [];
  const run = async (command, args) => {
    calls.push(args);
    if (command === 'pnpm') throw new Error('synthetic typecheck');
  };
  await assert.rejects(buildFrontend({ ...dir, run }), /synthetic typecheck/);
  assert.equal(calls.length, 2);
  const declaration = join(dir.workDir, 'api.generated.d.ts');
  assert.equal(calls[0].at(-1), declaration);
  const config = JSON.parse(await readFile(calls[1].at(-1), 'utf8'));
  assert.deepEqual(config.compilerOptions.paths['@/types/api.generated'], [declaration]);
});

test('只向临时项目依次执行迁移和合成基线导入，保持原有两只标的口径', async (context) => {
  const dir = await workspace(context);
  const calls = [];
  await seedDatabase({
    ...dir,
    run: async (command, args, { cwd }) => {
      assert.equal(command, 'uv');
      assert.equal(cwd, dir.workDir);
      assert.equal(args[args.indexOf('--config') + 1], dir.configFile);
      calls.push(args);
    },
  });
  assert.equal(calls[0].at(-1), 'db-upgrade');
  assert.equal(calls[1].at(-2), 'seed');
  const data = JSON.parse(await readFile(calls[1].at(-1), 'utf8'));
  const baseline = syntheticBaseline(Date.UTC(2026, 1, 10));
  assert.equal(baseline.as_of_date, '2026-01-01');
  assert.deepEqual(data.positions, baseline.positions);
  assert.deepEqual(
    data.positions.map((p) => [p.symbol, p.reference_price, p.quantity, p.total_cost_fen]),
    [
      ['515880', '1', 1000, 100000],
      ['588170', '2', 500, 100000],
    ],
  );
});

test('命令执行器传播启动错误、异常退出码和信号', async () => {
  const run = createRunner(testing, new AbortController().signal);
  await assert.rejects(run('/nonexistent/trendfolio-e2e', []), { code: 'ENOENT' });
  await assert.rejects(run(process.execPath, ['-e', 'process.exit(7)']), /exited with 7/);
  await assert.rejects(
    run(process.execPath, ['-e', "process.kill(process.pid,'SIGTERM')"]),
    /SIGTERM/,
  );
});

test('超时后强制结束忽略中断的命令', { timeout: 5000 }, async () => {
  const run = createRunner(
    { ...testing, command_timeout_seconds: 0.4 },
    new AbortController().signal,
  );
  await assert.rejects(
    run(process.execPath, ['-e', "process.on('SIGINT',()=>{});setInterval(()=>{},1000)"]),
    /configured command timeout/,
  );
});

test('用户中断会终止当前命令并阻止下一阶段启动', async () => {
  const controller = new AbortController();
  const run = createRunner(testing, controller.signal);
  const pending = run(process.execPath, ['-e', 'setInterval(()=>{},1000)']);
  await delay(50);
  controller.abort(new Error('Interrupted'));
  await assert.rejects(pending, /Interrupted/);
  await assert.rejects(run('/nonexistent/should-not-start', []), /Interrupted/);
});

test('启动器先退出时仍清理同组内忽略中断的工作进程', { timeout: 8000 }, async (context) => {
  const { workDir } = await workspace(context);
  const controller = new AbortController();
  const run = createRunner(testing, controller.signal);
  const worker = `
    process.on('SIGINT', () => {});
    require('node:fs').writeFileSync('ready',String(process.pid));
    setTimeout(() => process.exit(0), 4000);
  `;
  const launcher = `require('node:child_process').spawn(process.execPath, ['-e', ${JSON.stringify(worker)}]);`;
  const pending = assert.rejects(
    run(process.execPath, ['-e', launcher], { cwd: workDir }),
    /Interrupted/,
  );
  let pid;
  try {
    for (let i = 0; i < 100 && !pid; i++) {
      try {
        pid = Number(await readFile(join(workDir, 'ready'), 'utf8'));
      } catch (error) {
        if (error.code !== 'ENOENT') throw error;
      }
      if (!pid) await delay(20);
    }
    assert.ok(pid > 0);
  } finally {
    controller.abort(new Error('Interrupted'));
    await pending;
  }
  for (let i = 0; i < 30; i++) {
    try {
      process.kill(pid, 0);
    } catch (error) {
      assert.equal(error.code, 'ESRCH');
      return;
    }
    await delay(20);
  }
  assert.fail('工作进程未退出');
});
