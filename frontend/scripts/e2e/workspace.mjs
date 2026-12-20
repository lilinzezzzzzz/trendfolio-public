import { once } from 'node:events';
import { cp, mkdir, symlink, writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import { join } from 'node:path';
import { stringify } from 'smol-toml';
import { projectRoot } from '../tooling/project-config.mjs';

async function unusedPort(host) {
  const socket = createServer();
  socket.listen(0, host);
  await once(socket, 'listening');
  const port = socket.address().port;
  await new Promise((resolve, reject) =>
    socket.close((error) => (error ? reject(error) : resolve())),
  );
  return port;
}

export function isolatedSettings(source, workDir) {
  const settings = globalThis.structuredClone(source);
  settings.frontend_dir = join(workDir, 'dist');
  settings.frontend_clean_output = false;
  settings.data_dir = join(workDir, 'data');
  settings.research.storage.workflow_dir = join(workDir, 'private/workflow');
  // 主行情复用也会触发补取。同花顺场景由浏览器用例提供合成响应。
  settings.research.data.sources.hithink.enabled = false;
  settings.security.api_token = '';
  settings.backup_directory = join(workDir, 'backups');
  settings.serve_frontend = true;
  settings.service.host = settings.testing.host;
  settings.logging.directory = join(workDir, 'logs');
  settings.logging.console = false;
  settings.allowed_hosts = [settings.testing.host];
  settings.allowed_origins = [];
  return settings;
}

export async function prepareWorkspace({ workDir, settings, configFile }) {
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
  await writeFile(configFile, stringify(settings));
}

export async function configureService({ settings, configFile }) {
  const port = await unusedPort(settings.testing.host);
  const host = settings.testing.host.includes(':')
    ? `[${settings.testing.host}]`
    : settings.testing.host;
  const baseURL = `http://${host}:${port}`;
  settings.service.port = port;
  settings.allowed_origins = [baseURL];
  await writeFile(configFile, stringify(settings));
  return baseURL;
}
