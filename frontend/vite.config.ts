import { resolve } from 'node:path';
import { defineConfig } from 'vite';
import { configFile, projectRoot, readProjectSettings } from './scripts/tooling/project-config.mjs';
import { createViteSettings, readViteDevSettings } from './scripts/tooling/vite-settings.mjs';

export default defineConfig(({ command, isPreview }) => {
  const localConfig = process.env.TRENDFOLIO_VITE_CONFIG_FILE;
  const devServer =
    command === 'serve' && isPreview !== true
      ? readViteDevSettings(localConfig ? resolve(projectRoot, localConfig) : undefined)
      : undefined;
  return createViteSettings(readProjectSettings(configFile), devServer);
});
