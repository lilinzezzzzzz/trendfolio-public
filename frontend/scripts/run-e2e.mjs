import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import {
  configFile as canonicalConfig,
  projectRoot,
  readProjectSettings,
} from './tooling/project-config.mjs';
import { buildFrontend } from './e2e/build.mjs';
import { runPlaywright } from './e2e/playwright.mjs';
import { createRunner } from './e2e/process.mjs';
import { seedDatabase } from './e2e/seed.mjs';
import { configureService, isolatedSettings, prepareWorkspace } from './e2e/workspace.mjs';

const { values } = parseArgs({ options: { config: { type: 'string' } } });
// 仅允许省略启动配置文件的位置参数，应用配置字段仍须完整提供。
const source = values.config === undefined ? canonicalConfig : resolve(projectRoot, values.config);
const original = readProjectSettings(source);
const parent = original.testing.temporary_directory;
await mkdir(parent, { recursive: true });
const workDir = await mkdtemp(join(parent, 'agent-task.'));
const configFile = join(workDir, 'app.toml');

const controller = new AbortController();
const interrupt = () => controller.abort(new Error('Interrupted'));
process.on('SIGINT', interrupt);
process.on('SIGTERM', interrupt);
let passed = false;
try {
  const settings = isolatedSettings(original, workDir);
  const run = createRunner(settings.testing, controller.signal);
  const context = { workDir, configFile, settings, run };
  await prepareWorkspace(context);
  await buildFrontend(context);
  const baseURL = await configureService(context);
  await seedDatabase(context);
  await runPlaywright(context, baseURL);
  passed = true;
} catch (error) {
  console.error(error.message);
  const log = join(workDir, 'logs', original.logging.filename);
  try {
    console.error(await readFile(log, 'utf8'));
  } catch (problem) {
    if (problem.code !== 'ENOENT') console.error(problem.message);
  }
  console.error('Diagnostics retained:', workDir);
  process.exitCode = controller.signal.aborted ? 130 : 1;
} finally {
  process.off('SIGINT', interrupt);
  process.off('SIGTERM', interrupt);
  if (passed && !original.testing.keep_artifacts) {
    await rm(workDir, { recursive: true, force: true });
  } else if (passed) {
    console.log('Verification artifacts:', workDir);
  }
}
