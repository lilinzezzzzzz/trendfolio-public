import { writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { frontendRoot, packageCLI } from './process.mjs';
import { createPlaywrightSettings } from '../tooling/playwright-settings.mjs';

export function playwrightSettings({ workDir, configFile, settings }, baseURL) {
  const { testing } = settings;
  const config = createPlaywrightSettings(testing);
  const serviceCommand = `sh entrypoints/service.sh run --config '${configFile.replaceAll("'", "'\\''")}'`;
  return {
    ...config,
    testDir: join(frontendRoot, 'e2e'),
    outputDir: join(workDir, 'results'),
    use: { ...config.use, baseURL },
    webServer: {
      command: serviceCommand,
      cwd: workDir,
      url: baseURL + '/api/health',
      reuseExistingServer: false,
      timeout: testing.command_timeout_seconds * 1000,
      gracefulShutdown: {
        signal: 'SIGINT',
        timeout: testing.termination_grace_seconds * 1000,
      },
    },
  };
}

export async function runPlaywright(context, baseURL) {
  const configFile = join(context.workDir, 'playwright.config.mjs');
  const config = playwrightSettings(context, baseURL);
  await writeFile(configFile, 'export default ' + JSON.stringify(config) + ';');
  await context.run(
    process.execPath,
    [packageCLI('@playwright/test', 'cli.js'), 'test', '--config', configFile],
    { cwd: frontendRoot },
  );
}
