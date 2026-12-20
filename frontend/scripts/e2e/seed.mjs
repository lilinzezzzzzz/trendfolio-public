import { writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { syntheticTargets } from '../../e2e/fixtures/synthetic-targets.ts';

export function syntheticBaseline(now = Date.now()) {
  return {
    as_of_date: new Date(now - 40 * 86400000).toISOString().slice(0, 10),
    source: 'synthetic-e2e-only',
    cash_fen: 50000,
    positions: syntheticTargets.map(({ symbol, name, quantity, price }) => ({
      symbol,
      name,
      quantity,
      total_cost_fen: quantity * price * 100,
      reference_price: String(price),
    })),
  };
}

export async function seedDatabase({ run, workDir, configFile }) {
  const cli = [
    'run',
    '--directory',
    'backend',
    'python',
    '-m',
    'entrypoints.cli',
    '--config',
    configFile,
  ];
  await run('uv', [...cli, 'db-upgrade'], { cwd: workDir });
  const baselineFile = join(workDir, 'synthetic-baseline.json');
  await writeFile(baselineFile, JSON.stringify(syntheticBaseline()));
  await run('uv', [...cli, 'seed', baselineFile], { cwd: workDir });
}
