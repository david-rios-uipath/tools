import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import http from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import WebSocket, { WebSocketServer } from 'ws';
import { startRelay } from './relay.mjs';

const waitMessage = (ws) => once(ws, 'message').then(([data]) => JSON.parse(data.toString()));
test('the paired page exchanges unchanged frames and the trace identifies kept prompts without saving their contents', async (t) => {
  const dir = await mkdtemp(join(tmpdir(), 'diagnose-relay-'));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const backend = http.createServer();
  const wss = new WebSocketServer({
    noServer: true,
    handleProtocols: (protocols) => (protocols.has('uip-agent-bridge.v1') ? 'uip-agent-bridge.v1' : false),
  });
  const secret = 'secret.fixture-test-pairing-code';
  let attempts = 0;
  backend.on('upgrade', (req, socket, head) => {
    attempts++;
    if (
      req.headers.origin !== 'https://example.test' ||
      !req.headers['sec-websocket-protocol']
        ?.split(',')
        .map((s) => s.trim())
        .includes(secret) ||
      req.headers.host !== '127.0.0.1:' + backend.address().port
    ) {
      socket.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n');
      return;
    }
    wss.handleUpgrade(req, socket, head, (ws) => wss.emit('connection', ws));
  });
  backend.listen(0, '127.0.0.1');
  await once(backend, 'listening');
  t.after(() => {
    wss.close();
    backend.close();
  });
  const relay = startRelay(0, backend.address().port, dir);
  await once(relay, 'listening');
  t.after(() => relay.close());
  const url = 'ws://127.0.0.1:' + relay.address().port;
  async function rejection(code, options) {
    const page = new WebSocket(url, ['uip-agent-bridge.v1', code], options);
    const [err] = await once(page, 'error');
    assert.match(err.message, /403/);
  }
  await rejection(secret, { origin: 'https://example.test', headers: { host: 'evil.invalid' } });
  assert.equal(attempts, 0);
  await rejection('secret.other', { origin: 'https://example.test' });
  await rejection(secret, { origin: 'https://wrong.invalid' });
  assert.equal(attempts, 2);
  const accepted = once(wss, 'connection');
  const page = new WebSocket(url, ['uip-agent-bridge.v1', secret], { origin: 'https://example.test' });
  await once(page, 'open');
  const [bridge] = await accepted;
  t.after(() => {
    page.terminate();
    bridge.terminate();
  });
  assert.equal(page.protocol, 'uip-agent-bridge.v1');
  const flow = (prompt) =>
    JSON.stringify({ nodes: [{ id: 'private-agent-name', inputs: { systemPrompt: prompt } }] });
  const file = 'private-flow-name.flow';
  const exchange = async (sender, receiver, body, split = false) => {
    const got = waitMessage(receiver);
    const txt = JSON.stringify(body);
    if (split) {
      sender.send(txt.slice(0, 15), { fin: false });
      sender.send(txt.slice(15), { fin: true });
    } else sender.send(txt);
    assert.deepEqual(await got, body);
  };
  const call = (n, name, args) => ({
    jsonrpc: '2.0',
    id: 'bridge-' + n,
    method: '_editor/tools_call',
    params: { name, args },
  });
  const reply = (n, result) => ({ jsonrpc: '2.0', id: 'bridge-' + n, result: { result } });
  await exchange(page, bridge, {
    gateway: 'pair',
    context: 'SECRET CONTEXT',
    signIn: { organization: 'SECRET ORG' },
  });
  await exchange(bridge, page, call(1, 'read-project', {}));
  await exchange(
    page,
    bridge,
    reply(1, { document: file, files: [{ path: file, content: flow('SECRET BASE') }] }),
    true,
  );
  await exchange(
    bridge,
    page,
    call(2, 'write-files', {
      files: [{ path: file, base: flow('SECRET BASE'), content: flow('SECRET AGENT') }],
    }),
  );
  const final = reply(2, {
    files: [{ path: file, content: flow('SECRET EDITOR') }],
    clashes: ['nodes[private-agent-name].inputs.systemPrompt'],
  });
  const sha = (value) => createHash('sha256').update(JSON.stringify(value)).digest('hex');
  final.__agentDiagnose = {
    version: 1,
    events: [
      {
        operation: 'editor.merge',
        source: 'three-way-merge',
        timestamp: Date.now(),
        fields: [
          {
            nodeId: sha('private-agent-name'),
            field: 'systemPrompt',
            base: sha('SECRET BASE'),
            agent: sha('SECRET AGENT'),
            after: sha('SECRET EDITOR'),
            freeForm: 'SECRET RAW',
          },
          { nodeId: 'SECRET RAW NODE ID', field: 'systemPrompt' },
        ],
      },
    ],
  };
  await exchange(page, bridge, final);
  await exchange(bridge, page, call(3, 'list-issues', { secret: 'SECRET ARGS' }));
  await exchange(page, bridge, reply(3, { issues: ['SECRET ISSUE'] }));
  await exchange(bridge, page, call(4, 'tool-timings', {}));
  const span = { name: 'write: wait for validation', startedAt: 1000, ms: 5000, hidden: true };
  await exchange(page, bridge, reply(4, { spans: [span, span, { name: 'SECRET\nNAME', startedAt: 1, ms: 1 }] }));
  const content = await readFile(join(dir, 'events-relay.jsonl'), 'utf8');
  assert.doesNotMatch(content, /SECRET|private-agent-name|private-flow-name|fixture-test-pairing-code/);
  const events = content.trim().split('\n').map(JSON.parse);
  const conflict = events.find((e) => e.evidence === 'wire-clash');
  assert.equal(conflict.fields[0].field, 'systemPrompt');
  const { base, incoming, kept } = conflict.fields[0];
  assert.equal(new Set([base, incoming, kept]).size, 3);
  assert.match(kept, /^[a-f0-9]{64}$/);
  assert.equal(events.find((e) => e.kind === 'bridge.read' && e.phase === 'success').fields[0].after, base);
  const probe = events.find((e) => e.evidence === 'editor-probe');
  assert.equal(probe.fields.length, 1);
  assert.equal(probe.fields[0].after, kept);
  assert.equal(probe.fields[0].base, base);
  assert.equal(probe.fields[0].agent, incoming);
  assert.equal(probe.fields[0].nodeId, conflict.fields[0].nodeId);
  assert.equal(probe.operationId, conflict.operationId);
  assert.deepEqual(
    events.filter((e) => e.kind === 'page.tool').map((e) => [e.operation, e.phase]),
    [['list-issues', 'start'], [undefined, 'success'], ['tool-timings', 'start'], [undefined, 'success']],
  );
  const measured = events.filter((e) => String(e.operationId).startsWith('page:'));
  assert.deepEqual(measured.map((e) => [e.kind, e.timestamp]), [['start', 1000], ['end', 6000]]);
  assert.equal(measured[0].hidden, true);
  const writes = events.filter((e) => e.kind === 'bridge.write');
  assert.equal(writes[0].operationId, conflict.operationId);
  assert.equal(writes[1].operationId, conflict.operationId);
});
