import { link, mkdtemp, rm, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';

// 在目标目录内完成写入。默认只创建新文件，日终报告允许原子替换。
export async function writeReport(destination, html, publish = link) {
  const temporaryDirectory = await mkdtemp(join(dirname(destination), '.report-'));
  try {
    const temporaryReport = join(temporaryDirectory, 'report.html');
    await writeFile(temporaryReport, html, 'utf8');
    await publish(temporaryReport, destination);
  } finally {
    await rm(temporaryDirectory, { recursive: true });
  }
}
