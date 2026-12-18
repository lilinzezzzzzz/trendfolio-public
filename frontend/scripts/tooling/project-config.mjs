import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const projectRoot = fileURLToPath(new URL('../../../', import.meta.url));
// 仅用于定位启动配置文件，不为应用配置字段提供回退值。
export const configFile = resolve(projectRoot, 'configs/app.toml');

function exportProjectData(path, command) {
  const output = execFileSync(
    'uv',
    [
      '--no-cache',
      'run',
      '--no-sync',
      '--frozen',
      '--directory',
      resolve(projectRoot, 'backend'),
      'python',
      '-m',
      'entrypoints.cli',
      '--config',
      path,
      command,
    ],
    { encoding: 'utf8', maxBuffer: 10 * 1024 * 1024 },
  );
  return JSON.parse(output);
}

export function readProjectSettings(path) {
  return exportProjectData(path, 'export-settings');
}

export function readOpenApiSchema() {
  return exportProjectData(configFile, 'export-openapi');
}
