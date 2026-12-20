import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import {
  createViteSettings,
  readViteDevSettings,
} from '../../../scripts/tooling/vite-settings.mjs';

const validFields = {
  host: '"127.0.0.1"',
  port: '5417',
  proxy_target: '"http://127.0.0.1:8432"',
  strict_port: 'true',
  change_origin: 'true',
};

function writeConfig(context, fields) {
  const directory = mkdtempSync(join(tmpdir(), 'agent-task.'));
  context.after(() => rmSync(directory, { recursive: true, force: true }));
  const file = join(directory, 'vite.toml');
  const assignments = Object.entries(fields).map(([key, value]) => `${key} = ${value}`);
  writeFileSync(file, `${assignments.join('\n')}\n`, 'utf8');
  return file;
}

test('maps explicit dev ports and preserves false for change_origin', (context) => {
  const file = writeConfig(context, { ...validFields, change_origin: 'false' });
  assert.deepEqual(readViteDevSettings(file), {
    host: '127.0.0.1',
    port: 5417,
    strictPort: true,
    proxy: { '/api': { target: 'http://127.0.0.1:8432', changeOrigin: false } },
  });
});

test('accepts HTTPS with an IPv6 host and a base path', (context) => {
  const file = writeConfig(context, {
    ...validFields,
    proxy_target: '"https://[::1]:8432/base"',
  });
  assert.equal(readViteDevSettings(file).proxy['/api'].target, 'https://[::1]:8432/base');
});

for (const scheme of ['http', 'https']) {
  test(`rejects port 0 in an ${scheme} proxy target`, (context) => {
    const file = writeConfig(context, {
      ...validFields,
      proxy_target: `"${scheme}://127.0.0.1:0"`,
    });
    assert.throws(() => readViteDevSettings(file), /proxy_target must not use port 0/);
  });
}

for (const field of Object.keys(validFields)) {
  test(`rejects a missing ${field}`, (context) => {
    const fields = { ...validFields };
    delete fields[field];
    assert.throws(
      () => readViteDevSettings(writeConfig(context, fields)),
      new RegExp(`: ${field} must be`),
    );
  });
}

test('rejects unknown fields', (context) => {
  const file = writeConfig(context, { ...validFields, unexpected: 'true' });
  assert.throws(() => readViteDevSettings(file), /unknown fields unexpected/);
});

const invalidFields = [
  ['host', '""'],
  ['host', 'true'],
  ['host', '" localhost"'],
  ['port', '0'],
  ['port', '-1'],
  ['port', '65536'],
  ['port', '5417.0'],
  ['port', '"5417"'],
  ['port', 'true'],
  ['proxy_target', '"ftp://127.0.0.1"'],
  ['proxy_target', '"/api"'],
  ['proxy_target', '"http://"'],
  ['proxy_target', '"http:///127.0.0.1"'],
  ['proxy_target', '"http://127.0.0.1:65536"'],
  ['proxy_target', '"http://@127.0.0.1"'],
  ['proxy_target', '"http://user@127.0.0.1"'],
  ['strict_port', 'false'],
  ['strict_port', '"true"'],
  ['change_origin', '"false"'],
];

for (const [field, value] of invalidFields) {
  test(`rejects ${field} = ${value}`, (context) => {
    const file = writeConfig(context, { ...validFields, [field]: value });
    assert.throws(() => readViteDevSettings(file), new RegExp(`: ${field} must be`));
  });
}

test('build config only exposes application identification and has no dev server options', () => {
  const settings = {
    application: { title: 'Synthetic app', version: '9.8.7', docs_path: '/internal-docs' },
    frontend_dir: '/synthetic-dist',
    frontend_clean_output: false,
    allowed_hosts: ['localhost', 'synthetic.test'],
    allowed_origins: ['https://synthetic.test'],
  };
  const config = createViteSettings(settings);
  assert.deepEqual(config.define, {
    __APPLICATION_INFO__: '{"title":"Synthetic app","version":"9.8.7"}',
  });
  assert.equal(config.server, undefined);
  assert.deepEqual(config.build, { outDir: '/synthetic-dist', emptyOutDir: false });
});

test('默认开发配置与源码别名按脚本位置定位，并保留主机白名单', () => {
  const server = readViteDevSettings();
  assert.equal(server.strictPort, true);
  assert.ok(server.proxy['/api'].target.startsWith('http'));
  const config = createViteSettings(
    {
      application: { title: '合成应用', version: 'test' },
      frontend_dir: '/synthetic-dist',
      frontend_clean_output: false,
      allowed_hosts: ['localhost'],
    },
    server,
  );
  assert.equal(config.resolve.alias['@'], fileURLToPath(new URL('../../../src', import.meta.url)));
  assert.deepEqual(config.server.allowedHosts, ['localhost']);
});
