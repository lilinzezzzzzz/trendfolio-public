import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { cp, mkdir, mkdtemp, readFile, rm, symlink, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { createServer } from 'node:net';
import { dirname, join, resolve } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { clearTimeout, setTimeout } from 'node:timers';
import { parseArgs } from 'node:util';
import { stringify } from 'smol-toml';
import {
  configFile as canonicalConfig,
  projectRoot,
  readProjectSettings,
} from './tooling/project-config.mjs';

const require = createRequire(import.meta.url);
const frontendRoot = join(projectRoot, 'frontend');
const { values } = parseArgs({ options: { config: { type: 'string' } } });
// 仅允许省略启动配置文件的位置参数，应用配置字段仍须完整提供。
const source = values.config === undefined ? canonicalConfig : resolve(projectRoot, values.config);
const settings = readProjectSettings(source);
const parent = settings.testing.temporary_directory;
await mkdir(parent, { recursive: true });
const workDir = await mkdtemp(join(parent, 'agent-task.'));
const configFile = join(workDir, 'app.toml');
const children = new Set();
let interrupted = false;
let passed = false;

function stop(child, signal = 'SIGINT') {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  try {
    process.kill(-child.pid, signal);
  } catch (error) {
    if (error.code !== 'ESRCH') throw error;
  }
}

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.once(signal, () => {
    interrupted = true;
    for (const child of children) stop(child);
  });
}

async function run(command, argv, options = {}) {
  if (interrupted) throw new Error('Interrupted');
  const child = spawn(command, argv, {
    cwd: projectRoot,
    stdio: 'inherit',
    detached: true,
    ...options,
  });
  children.add(child);
  let timedOut = false;
  let forceStop;
  const timeout = setTimeout(() => {
    timedOut = true;
    stop(child);
    forceStop = setTimeout(
      () => stop(child, 'SIGKILL'),
      settings.testing.termination_grace_seconds * 1000,
    );
  }, settings.testing.command_timeout_seconds * 1000);
  try {
    const [code] = await once(child, 'exit');
    if (timedOut) throw new Error(`${command} exceeded the configured command timeout`);
    if (code !== 0) throw new Error(`${command} exited with ${code}`);
  } finally {
    children.delete(child);
    clearTimeout(timeout);
    clearTimeout(forceStop);
  }
}

function packageCLI(name, path) {
  return join(dirname(require.resolve(`${name}/package.json`)), path);
}

async function unusedPort() {
  const socket = createServer();
  socket.listen(0, settings.testing.host);
  await once(socket, 'listening');
  const port = socket.address().port;
  await new Promise((resolve, reject) =>
    socket.close((error) => (error ? reject(error) : resolve())),
  );
  return port;
}

try {
  // 独立项目副本拥有自己的实例记录，避免占用日常服务的 .run。
  await mkdir(join(workDir, 'entrypoints'));
  await cp(join(projectRoot, 'entrypoints/service.sh'), join(workDir, 'entrypoints/service.sh'));
  const backendRoot = join(workDir, 'backend');
  await mkdir(backendRoot);
  for (const name of [
    'app',
    'entrypoints',
    'maintenance',
    'migrations',
    'pyproject.toml',
    'uv.lock',
    '.python-version',
    'alembic.ini',
  ]) {
    await cp(join(projectRoot, 'backend', name), join(backendRoot, name), {
      recursive: true,
      filter: (sourcePath) => sourcePath.split('/').at(-1) !== '__pycache__',
    });
  }
  await symlink(join(projectRoot, 'backend/.venv'), join(backendRoot, '.venv'), 'dir');
  settings.frontend_dir = join(workDir, 'dist');
  settings.frontend_clean_output = false;
  await writeFile(configFile, stringify(settings));
  // 使用隔离的声明文件检查源码与 E2E，避免改写日常开发使用的生成类型。
  const declarations = join(workDir, 'api.generated.d.ts');
  await run(process.execPath, [
    join(frontendRoot, 'scripts/generate-api-types.mjs'),
    '--output',
    declarations,
  ]);
  const testTsconfig = join(workDir, 'tsconfig.json');
  await symlink(join(frontendRoot, 'node_modules'), join(workDir, 'node_modules'), 'dir');
  await writeFile(
    testTsconfig,
    JSON.stringify({
      extends: join(frontendRoot, 'tsconfig.json'),
      compilerOptions: {
        paths: { '@/types/api.generated': [declarations], '@/*': [join(frontendRoot, 'src/*')] },
      },
      exclude: [join(frontendRoot, 'src/types/api.generated.d.ts')],
    }),
  );
  await run('pnpm', ['run', 'typecheck:only', '--project', testTsconfig], { cwd: frontendRoot });
  const generatedViteConfig = join(workDir, 'vite.config.mjs');
  const viteFactory = new URL('./tooling/vite-settings.mjs', import.meta.url).href;
  const settingsReader = new URL('./tooling/project-config.mjs', import.meta.url).href;
  await writeFile(
    generatedViteConfig,
    `
import { createViteSettings } from ${JSON.stringify(viteFactory)};
import { readProjectSettings } from ${JSON.stringify(settingsReader)};
export default createViteSettings(readProjectSettings(${JSON.stringify(configFile)}));
`,
  );
  await run(
    process.execPath,
    [packageCLI('vite', 'bin/vite.js'), 'build', '--config', generatedViteConfig],
    { cwd: frontendRoot },
  );
  const port = await unusedPort();
  const host = settings.testing.host.includes(':')
    ? `[${settings.testing.host}]`
    : settings.testing.host;
  const baseURL = `http://${host}:${port}`;
  settings.data_dir = join(workDir, 'data');
  settings.research.storage.workflow_dir = join(workDir, 'private/workflow');
  settings.security.api_token = '';
  settings.backup_directory = join(workDir, 'backups');
  settings.serve_frontend = true;
  settings.service.host = settings.testing.host;
  settings.service.port = port;
  settings.logging.directory = join(workDir, 'logs');
  settings.logging.console = false;
  settings.allowed_origins = [baseURL];
  settings.allowed_hosts = [settings.testing.host];
  await writeFile(configFile, stringify(settings));
  await run(
    'uv',
    [
      'run',
      '--directory',
      'backend',
      'python',
      '-m',
      'entrypoints.cli',
      '--config',
      configFile,
      'db-upgrade',
    ],
    { cwd: workDir },
  );
  const baselineFile = join(workDir, 'synthetic-baseline.json');
  await writeFile(
    baselineFile,
    JSON.stringify({
      as_of_date: new Date(Date.now() - 40 * 86400000).toISOString().slice(0, 10),
      source: 'synthetic-e2e-only',
      cash_fen: 50000,
      positions: [
        {
          symbol: '515880',
          name: '合成通信测试ETF',
          quantity: 1000,
          total_cost_fen: 100000,
          reference_price: '1',
        },
        {
          symbol: '588170',
          name: '合成半导体测试ETF',
          quantity: 500,
          total_cost_fen: 100000,
          reference_price: '2',
        },
      ],
    }),
  );
  await run(
    'uv',
    [
      'run',
      '--directory',
      'backend',
      'python',
      '-m',
      'entrypoints.cli',
      '--config',
      configFile,
      'seed',
      baselineFile,
    ],
    { cwd: workDir },
  );

  const runtimeFile = join(workDir, 'playwright.json');
  await writeFile(
    runtimeFile,
    JSON.stringify({
      baseURL,
      outputDir: join(workDir, 'results'),
      testing: settings.testing,
    }),
  );
  const generatedConfig = join(workDir, 'playwright.config.mjs');
  const testFactory = new URL('./tooling/playwright-settings.mjs', import.meta.url).href;
  const serviceCommand = `sh entrypoints/service.sh run --config '${configFile.replaceAll("'", "'\\''")}'`;
  await writeFile(
    generatedConfig,
    `
import { createPlaywrightSettings } from ${JSON.stringify(testFactory)};
import { readFileSync } from 'node:fs';
const runtime = JSON.parse(readFileSync(${JSON.stringify(runtimeFile)}, 'utf8'));
const config = createPlaywrightSettings(runtime.testing);
export default {
  ...config,
  testDir: ${JSON.stringify(join(frontendRoot, 'e2e'))},
  outputDir: runtime.outputDir,
  use: { ...config.use, baseURL: runtime.baseURL },
  webServer: {
    command: ${JSON.stringify(serviceCommand)},
    cwd: ${JSON.stringify(workDir)},
    url: runtime.baseURL + '/api/health',
    reuseExistingServer: false,
    timeout: runtime.testing.command_timeout_seconds * 1000,
    gracefulShutdown: {
      signal: 'SIGINT',
      timeout: runtime.testing.termination_grace_seconds * 1000,
    },
  },
};
`,
  );
  await run(
    process.execPath,
    [packageCLI('@playwright/test', 'cli.js'), 'test', '--config', generatedConfig],
    { cwd: frontendRoot },
  );
  passed = true;
} catch (error) {
  console.error(error.message);
  console.error(
    await readFile(join(workDir, 'logs', settings.logging.filename), 'utf8').catch(() => ''),
  );
  console.error('Diagnostics retained:', workDir);
  process.exitCode = interrupted ? 130 : 1;
} finally {
  const owned = [...children];
  const exits = owned.map((child) => once(child, 'exit').catch(() => {}));
  for (const child of owned) stop(child);
  await Promise.race([
    Promise.all(exits),
    delay(settings.testing.termination_grace_seconds * 1000),
  ]);
  for (const child of owned) stop(child, 'SIGKILL');
  await Promise.all(exits);
  if (passed && !settings.testing.keep_artifacts) {
    await rm(workDir, { recursive: true, force: true });
  } else if (passed) {
    console.log('Verification artifacts:', workDir);
  }
}
