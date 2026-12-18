import { mkdir, mkdtemp, readFile, rename, rm, writeFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import openapiTS, { astToString } from 'openapi-typescript';
import { projectRoot, readOpenApiSchema } from './tooling/project-config.mjs';

const args = process.argv.slice(2);
const check = args.includes('--check');
const outputIndex = args.indexOf('--output');
const output =
  outputIndex >= 0
    ? resolve(args[outputIndex + 1])
    : resolve(projectRoot, 'frontend/src/types/api.generated.d.ts');

try {
  const ast = await openapiTS(readOpenApiSchema());
  const contents = '// 由 pnpm api:types 自动生成，请勿手动修改。\n' + astToString(ast);
  const current = await readFile(output, 'utf8').catch((error) => {
    if (error.code === 'ENOENT') return null;
    throw error;
  });
  if (current === contents) {
    console.log('API types are current.');
  } else if (check) {
    console.error('API types are stale. Run: pnpm --dir frontend api:types');
    process.exitCode = 1;
  } else {
    const directory = dirname(output);
    await mkdir(directory, { recursive: true });
    const temporary = await mkdtemp(join(directory, '.api-types-'));
    try {
      const declaration = join(temporary, 'api.generated.d.ts');
      await writeFile(declaration, contents);
      await rename(declaration, output);
    } finally {
      await rm(temporary, { recursive: true, force: true });
    }
    console.log('Generated API types:', output);
  }
} catch (error) {
  console.error('Could not generate API types:', error.message);
  process.exitCode = 1;
}
