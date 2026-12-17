import { execFile } from 'node:child_process';
import { isAbsolute } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const launcher = fileURLToPath(
  new URL('../../../../backend/entrypoints/backend.sh', import.meta.url),
);
const run = promisify(execFile);

export async function publishClose(source, output, { mainHash, extraHash, snapshot }) {
  // 启动器会切换工作目录，直接沿用渲染入口已固定的路径。
  if (!isAbsolute(source) || !isAbsolute(output)) {
    throw new Error('发布日终报告需传入临时文件和目标文件的绝对路径。');
  }
  const args = [
    launcher,
    '-E',
    '-S',
    '-m',
    'entrypoints.publish_close',
    '--',
    source,
    output,
    mainHash,
    extraHash,
    snapshot,
  ];
  try {
    await run('sh', args, { env: { ...process.env, UV_OFFLINE: '1' } });
  } catch (error) {
    throw new Error(error.stderr?.trim() || '日终报告发布失败，请检查 uv 和项目 Python 环境。', {
      cause: error,
    });
  }
}
