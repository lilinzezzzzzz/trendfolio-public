import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { clearTimeout, setTimeout } from 'node:timers';
import { setTimeout as delay } from 'node:timers/promises';
import { performance } from 'node:perf_hooks';
import { projectRoot } from '../tooling/project-config.mjs';

const require = createRequire(import.meta.url);
export const frontendRoot = join(projectRoot, 'frontend');
export function packageCLI(name, path) {
  return join(dirname(require.resolve(`${name}/package.json`)), path);
}

function signalGroup(pid, signal) {
  try {
    return process.kill(-pid, signal);
  } catch (error) {
    if (error.code !== 'ESRCH') throw error;
    return false;
  }
}

async function stopGroup(pid, graceMs) {
  if (!pid || !signalGroup(pid, 'SIGINT')) return;
  // 包管理器可能先于实际工作进程退出，仍需等待同一进程组结束。
  const deadline = performance.now() + graceMs;
  while (signalGroup(pid, 0)) {
    const remaining = deadline - performance.now();
    if (remaining <= 0) {
      signalGroup(pid, 'SIGKILL');
      return;
    }
    await delay(Math.min(50, remaining));
  }
}

// 每个阶段都等待自己的进程退出。超时和用户中断共用同一个退出宽限期。
export function createRunner(testing, signal) {
  return async function run(command, argv, { cwd = projectRoot } = {}) {
    signal.throwIfAborted();
    const child = spawn(command, argv, { cwd, stdio: 'inherit', detached: true });
    let stopping;
    let timedOut = false;
    function stop() {
      stopping ??= stopGroup(child.pid, testing.termination_grace_seconds * 1000);
    }
    signal.addEventListener('abort', stop);
    const timeout = setTimeout(() => {
      timedOut = true;
      stop();
    }, testing.command_timeout_seconds * 1000);
    try {
      const [code, exitSignal] = await once(child, 'exit');
      signal.throwIfAborted();
      if (timedOut) throw new Error(`${command} exceeded the configured command timeout`);
      if (code !== 0) {
        stop();
        throw new Error(`${command} exited with ${exitSignal ?? code}`);
      }
    } finally {
      signal.removeEventListener('abort', stop);
      clearTimeout(timeout);
      await stopping;
    }
  };
}
