import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { portalPlugin } from './portal-plugin.mjs';
import * as probe from './portal-runtime.mjs';

const digest = (value) => createHash('sha256').update(JSON.stringify(value)).digest('hex');
const flow = (value) => JSON.stringify({ nodes: [{ id: 'private-node', inputs: { userPrompt: value } }] });

test('reload and merge observations follow their own write when two writes overlap', async () => {
  const socket = {};
  probe.connected(socket);
  const args = {};
  const first = probe.start(socket, args);
  const second = probe.start(socket, {});
  const sources = probe.tag(new Set(['companion']), probe.context(args));
  probe.observe(
    probe.context(sources),
    'editor.reload',
    'bridge-companion',
    flow('original'),
    flow('editor value'),
  );
  probe.observe(
    first,
    'editor.merge',
    'three-way-merge',
    flow('editor value'),
    flow('editor value'),
    flow('original'),
    flow('agent value'),
  );
  const result = await probe.envelope(first);
  const [reload, merge] = result.__agentDiagnose.events;
  assert.equal(reload.fields[0].after, merge.fields[0].before);
  assert.deepEqual(merge.fields, [
    {
      nodeId: digest('private-node'),
      field: 'userPrompt',
      before: digest('editor value'),
      after: digest('editor value'),
      base: digest('original'),
      agent: digest('agent value'),
    },
  ]);
  assert.equal(JSON.stringify(result).includes('private-node'), false);
  assert.equal(JSON.stringify(result).includes('editor value'), false);
  assert.deepEqual((await probe.envelope(second)).__agentDiagnose.events, []);
  probe.disconnected(socket);
});

test('only trusted inline prompt inputs are reported when a browser gesture occurs', async () => {
  const socket = {};
  probe.connected(socket);
  for (const [trusted, editable, field] of [
    [false, true, 'userPrompt'],
    [true, false, 'userPrompt'],
    [true, true, 'description'],
    [true, true, 'userPrompt'],
  ])
    probe.gesture(
      { nativeEvent: { isTrusted: trusted }, target: { isContentEditable: editable } },
      'agent',
      field,
    );
  const { events } = (await probe.envelope(probe.start(socket, {}))).__agentDiagnose;
  assert.equal(events.length, 1);
  assert.equal(events[0].operation, 'ui.gesture');
  assert.deepEqual(events[0].fields, [{ nodeId: digest('agent'), field: 'userPrompt' }]);
  probe.ambientReload(flow('one'), flow('two'));
  probe.disconnected(socket);
  assert.deepEqual(await probe.envelope(probe.start(socket, {})), {});
  probe.connected({});
});

test('the portal serves ordinary sources when the checkout is unsupported', () => {
  const dir = mkdtempSync(join(tmpdir(), 'portal-probe-test-'));
  try {
    const messages = [];
    const plugin = portalPlugin(dir, (msg) => messages.push(msg));
    plugin.configResolved();
    assert.match(messages[0], /unsupported source/);
    assert.equal(
      plugin.transform('original', join(dir, 'packages/portal/src/features/editor/EditorView.tsx')),
      undefined,
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test(
  'write diagnostics stay outside the tool result when the supported portal serves a bridge request',
  { skip: !process.env.FLOW_WORKBENCH_ROOT, timeout: 10000 },
  async () => {
    const { createRequire } = await import('node:module');
    const { pathToFileURL } = await import('node:url');
    const root = process.env.FLOW_WORKBENCH_ROOT;
    const resolve = createRequire(join(root, 'packages/portal/package.json')).resolve;
    const { createServer } = await import(pathToFileURL(resolve('vite')));
    const cacheDir = mkdtempSync(join(tmpdir(), 'portal-probe-vite-'));
    const server = await createServer({
      root,
      cacheDir,
      configFile: false,
      plugins: [portalPlugin(root)],
      server: { middlewareMode: true, hmr: false, watch: null },
      optimizeDeps: { noDiscovery: true },
    });
    try {
      const load = (p) => server.ssrLoadModule(p);
      const { BridgeConnection } = await load('/packages/agent-bridge/src/bridgeConnection.ts');
      const { registerAgentTool } = await load('/packages/agent-bridge/src/registry.ts');
      const { fileSyncTools } = await load('/packages/ub-host/src/agent-tools/fileSyncTools.ts');
      const diagnostic = await load('virtual:agent-diagnose-portal');
      const access = {
        read: async () => ({ name: 'demo.flow', content: flow('one') }),
        write: async (text, base, pending) => {
          diagnostic.observe(pending, 'editor.merge', 'three-way-merge', base, text, base, text);
          return { text, clashes: [] };
        },
      };
      for (const tool of fileSyncTools(() => access)) registerAgentTool(tool);
      let finished;
      const reply = new Promise((resolve) => {
        finished = resolve;
      });
      const socket = { send: (data) => finished(JSON.parse(data)), close() {} };
      const bridge = new BridgeConnection({
        host: 'Automate',
        connect: () => socket,
        pair: () => ({ context: '' }),
      });
      bridge.start('example');
      const receive = (frame) => socket.onmessage({ data: JSON.stringify(frame) });
      receive({ gateway: 'paired', contract: { ops: ['_editor/tools_call'] }, agent: 'example' });
      receive({
        id: 'bridge-1',
        method: '_editor/tools_call',
        params: {
          name: 'write-files',
          args: {
            files: [{ path: 'demo.flow', base: flow('one'), content: flow('two') }],
          },
        },
      });
      const frame = await reply;
      assert.deepEqual(frame.result, { result: { files: [], clashes: [] } });
      assert.equal(frame.__agentDiagnose.events[0].fields[0].after, digest('two'));
      assert.equal(JSON.stringify(frame).includes('private-node'), false);
      bridge.dispose();
    } finally {
      await server.close();
      rmSync(cacheDir, { recursive: true, force: true });
    }
  },
);
