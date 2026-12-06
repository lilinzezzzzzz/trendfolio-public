import { link, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';

export async function writeHtmlReport(templateUrl, data, outputPath) {
  const template = await readFile(templateUrl, 'utf8');
  const stylesheet = /<link rel="stylesheet" href="([^"]+)" \/>/;
  const cssPath = template.match(stylesheet)?.[1];
  if (!cssPath) throw new Error('HTML 模板缺少报告样式表。');
  const [css, script] = await Promise.all([
    readFile(new URL(cssPath, templateUrl), 'utf8'),
    readFile(new URL('./report.js', templateUrl), 'utf8'),
  ]);
  const payload = JSON.stringify(data, null, 2).replaceAll('<', '\\u003c');
  const html = template
    .replace(stylesheet, () => `<style>\n${css}</style>`)
    .replace(
      /(<script type="application\/json" id="report-data">)[\s\S]*?(<\/script>)/,
      (_, start, end) => `${start}\n${payload}\n${end}`,
    )
    .replace('<script src="./report.js"></script>', () => `<script>\n${script}</script>`);

  const temporaryDirectory = await mkdtemp(join(dirname(outputPath), '.report-'));
  try {
    const temporaryReport = join(temporaryDirectory, 'report.html');
    await writeFile(temporaryReport, html);
    await link(temporaryReport, outputPath);
  } finally {
    await rm(temporaryDirectory, { recursive: true });
  }
}
