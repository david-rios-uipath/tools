#!/usr/bin/env node
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
import { portalPlugin } from './portal-plugin.mjs';

if (process.argv.length !== 3 || process.argv[2] === '--help') {
  console.log('Usage: node portal.mjs /path/to/flow-workbench');
  process.exit(process.argv[2] === '--help' ? 0 : 2);
}

const repo = resolve(process.argv[2]);
const root = join(repo, 'packages/portal');
const require = createRequire(join(root, 'package.json'));
const { createServer } = await import(pathToFileURL(require.resolve('vite')));
const cacheDir = mkdtempSync(join(tmpdir(), 'agent-diagnose-vite-'));
process.on('exit', () => rmSync(cacheDir, { recursive: true, force: true }));
process.chdir(root);
const server = await createServer({
  root,
  cacheDir,
  configLoader: 'runner',
  configFile: join(root, 'vite.config.ts'),
  plugins: [portalPlugin(repo)],
});
await server.listen();
server.printUrls();
server.bindCLIShortcuts({ print: true });
