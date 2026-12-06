import { execFileSync } from 'node:child_process';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import openapiTS, { astToString } from 'openapi-typescript';
import { configFile } from './project-config.mjs';

const projectRoot = fileURLToPath(new URL('../../', import.meta.url));
const args = process.argv.slice(2);
const check = args.includes('--check');
const outputIndex = args.indexOf('--output');
const output =
  outputIndex >= 0
    ? resolve(args[outputIndex + 1])
    : resolve(projectRoot, 'frontend/src/types/api.generated.d.ts');

try {
  const schema = execFileSync(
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
      configFile,
      'export-openapi',
    ],
    { encoding: 'utf8', maxBuffer: 10 * 1024 * 1024 },
  );
  const ast = await openapiTS(JSON.parse(schema));
  const translations = JSON.parse(
    await readFile(new URL('./api-comment-translations.json', import.meta.url), 'utf8'),
  );
  // 仅翻译 JSDoc 说明，保留类型标识符、工具标签及默认值的原始含义。
  const declarations = astToString(ast).replace(/\/\*\*[\s\S]*?\*\//g, (comment) =>
    comment
      .split('\n')
      .map((line) => {
        const parts = /^(\s*(?:\/\*\*|\*(?!\/))[ \t]*)(.*?)([ \t]*(?:\*\/)?)$/.exec(line);
        if (!parts) return line;
        const [, prefix, body, suffix] = parts;
        const tag = body.startsWith('@description ') ? '@description ' : '';
        const text = body.slice(tag.length);
        return prefix + tag + (translations[text] ?? text) + suffix;
      })
      .join('\n'),
  );
  const contents = '// 由 pnpm api:types 自动生成，请勿手动修改。\n' + declarations;
  if (check) {
    const current = await readFile(output, 'utf8').catch((error) => {
      if (error.code === 'ENOENT') return null;
      throw error;
    });
    if (current !== contents) {
      console.error('API types are stale. Run: pnpm --dir frontend api:types');
      process.exitCode = 1;
    } else {
      console.log('API types are current.');
    }
  } else {
    await mkdir(dirname(output), { recursive: true });
    await writeFile(output, contents);
    console.log('Generated API types:', output);
  }
} catch (error) {
  console.error('Could not generate API types:', error.message);
  process.exitCode = 1;
}
