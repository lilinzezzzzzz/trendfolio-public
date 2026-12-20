import { symlink, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { frontendRoot, packageCLI } from './process.mjs';

export async function buildFrontend({ workDir, configFile, run }) {
  // 使用隔离的声明文件检查源码与 E2E，避免改写日常开发使用的生成类型。
  const declarations = join(workDir, 'api.generated.d.ts');
  await run(process.execPath, [
    join(frontendRoot, 'scripts/generate-api-types.mjs'),
    '--output',
    declarations,
  ]);
  const testTsconfig = join(workDir, 'tsconfig.json');
  await symlink(join(frontendRoot, 'node_modules'), join(workDir, 'node_modules'), 'dir');
  await writeFile(
    testTsconfig,
    JSON.stringify({
      extends: join(frontendRoot, 'tsconfig.json'),
      compilerOptions: {
        paths: { '@/types/api.generated': [declarations], '@/*': [join(frontendRoot, 'src/*')] },
      },
      exclude: [join(frontendRoot, 'src/types/api.generated.d.ts')],
    }),
  );
  await run('pnpm', ['run', 'typecheck:only', '--project', testTsconfig], { cwd: frontendRoot });
  const generatedViteConfig = join(workDir, 'vite.config.mjs');
  const viteFactory = new URL('../tooling/vite-settings.mjs', import.meta.url).href;
  const settingsReader = new URL('../tooling/project-config.mjs', import.meta.url).href;
  await writeFile(
    generatedViteConfig,
    `
import { createViteSettings } from ${JSON.stringify(viteFactory)};
import { readProjectSettings } from ${JSON.stringify(settingsReader)};
export default createViteSettings(readProjectSettings(${JSON.stringify(configFile)}));
`,
  );
  await run(
    process.execPath,
    [packageCLI('vite', 'bin/vite.js'), 'build', '--config', generatedViteConfig],
    { cwd: frontendRoot },
  );
}
