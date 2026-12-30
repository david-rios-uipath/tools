// A passive recorder for the existing uip bridge protocol. The private bridge authenticates
// the browser upgrade and owns pairing, reconnects, JSON-RPC, and all application frames.
import { createHash, createHmac, randomBytes } from 'node:crypto';
import { closeSync, constants, openSync, writeSync } from 'node:fs';
import http from 'node:http';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { Receiver } from 'ws';

const MAX_FRAME_BYTES = 33 * 1024 * 1024;
const promptNames = ['systemPrompt', 'userPrompt'];
const isFingerprint = (value) => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
const parse = (text) => {
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
};

function observer(record, fingerprint, protectDigest, connection) {
  let document;
  let editorTrace = false;
  let observations = new Map();
  const requests = new Map();
  const pageSpans = new Set();
  const toolName = (name) => typeof name === 'string' && /^[\w:. -]{1,80}$/.test(name);
  const fields = (file, content) => {
    const found = new Map();
    if (typeof content !== 'string') return found;
    if (file !== document && !/(^|\/)agent\.json$/.test(file)) return found;
    const data = parse(content);
    const fileId = fingerprint(file);
    function add(path, node, field, value) {
      const pathId = fingerprint(file + '\0' + path);
      found.set(path, {
        pathId,
        fileId,
        nodeId: node === undefined ? undefined : fingerprint(JSON.stringify(node)),
        field,
        value: fingerprint(JSON.stringify(value)),
      });
    }
    if (file === document) {
      // Use exactly the path syntax in the host's three-way merge (id-bearing lists).
      const stack = [[data, '', undefined]];
      while (stack.length) {
        const [value, path, node] = stack.pop();
        if (Array.isArray(value)) {
          value.forEach((item, i) => {
            stack.push([
              item,
              path + '[' + (item?.id ?? i) + ']',
              path.endsWith('nodes') && typeof item?.id === 'string' ? item.id : node,
            ]);
          });
        } else if (value && typeof value === 'object') {
          for (const [key, child] of Object.entries(value)) {
            const next = path ? path + '.' + key : key;
            if (path.endsWith('.inputs') && promptNames.includes(key)) add(next, node, key, child);
            else if (child && typeof child === 'object') stack.push([child, next, node]);
          }
        }
      }
    } else if (Array.isArray(data?.messages)) {
      for (const role of ['system', 'user']) {
        const message = data.messages.find((m) => m?.role === role);
        if (message?.content !== undefined)
          add('messages.' + role, undefined, role + 'Prompt', message.content);
      }
    }
    return found;
  };
  const fromBridge = (message) => {
    if (message.method !== '_editor/tools_call' || !/^bridge-\d+$/.test(message.id)) return;
    const { name, args } = message.params ?? {};
    const operationId = connection + ':' + message.id;
    if (name !== 'read-project' && name !== 'write-files') {
      // Every other page tool: its time on the wire, which the transcript's own interval contains.
      if (!toolName(name)) return;
      record({ kind: 'page.tool', operation: name, component: 'wire', operationId, phase: 'start' });
      requests.set(message.id, { kind: 'page.tool', operationId, name });
      return;
    }
    const kind = name === 'read-project' ? 'bridge.read' : 'bridge.write';
    const state = { kind, operationId };
    if (kind === 'bridge.write') {
      state.writes = new Map();
      const changes = [];
      for (const file of args?.files ?? []) {
        if (typeof file?.path !== 'string') continue;
        const incoming = fields(file.path, file.content);
        const base = fields(file.path, file.base);
        for (const path of new Set([...base.keys(), ...incoming.keys()])) {
          const item = incoming.get(path) ?? base.get(path);
          const { value, ...location } = item;
          const old = base.get(path)?.value ?? null;
          const next = incoming.get(path)?.value ?? null;
          if (old !== next)
            changes.push({
              ...location,
              base: old,
              incoming: next,
              baseProvided: typeof file.base === 'string',
            });
        }
        state.writes.set(file.path, { incoming, base });
      }
      record({ kind, operationId, phase: 'start', fileCount: state.writes.size, fields: changes });
    } else record({ kind, operationId, phase: 'start' });
    requests.set(message.id, state);
  };
  const fromPage = (message) => {
    if (message.method === '_editor/project_changed') {
      record({ kind: 'editor.changed' }); // The notification alone does not identify a writer.
      return;
    }
    const op = requests.get(message.id);
    if (!op || message.method !== undefined) return;
    requests.delete(message.id);
    const { kind, operationId } = op;
    if (kind === 'page.tool') {
      const spans = op.name === 'tool-timings' ? message.result?.result?.spans : undefined;
      // The page's own measurements: each span once, at the time the page says it ran.
      for (const span of Array.isArray(spans) ? spans : []) {
        if (!toolName(span?.name) || !Number.isSafeInteger(span.startedAt) || !Number.isSafeInteger(span.ms)) continue;
        if (span.startedAt < 0 || span.ms < 0) continue;
        const id = 'page:' + span.startedAt + ':' + span.name;
        if (pageSpans.has(id)) continue;
        pageSpans.add(id);
        record({
          timestamp: span.startedAt,
          kind: 'start',
          operation: span.name,
          component: 'page',
          operationId: id,
          hidden: span.hidden === true,
          failed: span.failed === true,
        });
        record({ timestamp: span.startedAt + span.ms, kind: 'end', operationId: id });
      }
      record({ kind, operationId, phase: message.error ? 'failure' : 'success' });
      return;
    }
    const extra = message.__agentDiagnose;
    if (kind === 'bridge.write' && extra?.version === 1 && Array.isArray(extra.events)) {
      if (!editorTrace) record({ kind: 'bridge.capability', editorTrace: true, wireCapture: true });
      editorTrace = true;
      for (const event of extra.events) {
        if (
          !['editor.reload', 'editor.merge', 'ui.gesture'].includes(event?.operation) ||
          !Number.isSafeInteger(event.timestamp) ||
          event.timestamp < 0 ||
          !Array.isArray(event.fields)
        )
          continue;
        const allowedSources = {
          'editor.reload': ['bridge-companion', 'new-agent-hydration', 'local-folder-poll'],
          'editor.merge': ['three-way-merge'],
          'ui.gesture': ['trusted-input'],
        };
        if (!allowedSources[event.operation].includes(event.source)) continue;
        const rows = [];
        for (const field of event.fields) {
          if (!promptNames.includes(field?.field) || !isFingerprint(field.nodeId)) continue;
          const row = { nodeId: protectDigest(field.nodeId), field: field.field };
          for (const key of ['before', 'after', 'base', 'agent'])
            if (isFingerprint(field[key])) row[key] = protectDigest(field[key]);
          rows.push(row);
        }
        record({
          kind: event.operation,
          operationId,
          timestamp: event.timestamp,
          sourceType: event.source,
          evidence: 'editor-probe',
          fields: rows,
        });
      }
    }
    const result = message.result?.result;
    if (message.error || !Array.isArray(result?.files) ||
        (kind === 'bridge.read' && typeof result.document !== 'string')) {
      record({ kind, operationId, phase: 'failure' });
      return;
    }
    if (kind === 'bridge.read') {
      document = result.document;
      const next = new Map();
      for (const file of result.files) {
        if (typeof file?.path !== 'string') continue;
        for (const item of fields(file.path, file.content).values()) next.set(item.pathId, item);
      }
      const changes = [];
      for (const path of new Set([...next.keys(), ...observations.keys()])) {
        const { value, ...location } = next.get(path) ?? observations.get(path);
        const before = observations.get(path)?.value ?? null;
        const after = next.get(path)?.value ?? null;
        if (before !== after) changes.push({ ...location, before, after });
      }
      record({ kind, operationId, phase: 'success', fileCount: result.files.length, fields: changes });
      observations = next;
    } else {
      const clashes = Array.isArray(result.clashes)
        ? result.clashes.filter((path) => typeof path === 'string')
        : [];
      const sent = op.writes.get(document);
      const merged = result.files.find((f) => f?.path === document);
      const kept = merged ? fields(document, merged.content) : sent?.incoming;
      if (clashes.length && sent) {
        const rows = clashes.map((path) => {
          const exact = sent.incoming.get(path) ?? sent.base.get(path) ?? kept?.get(path);
          // A whole-node clash may be reported. Do not project a child's value onto its parent.
          const field = exact?.field ?? 'other';
          return {
            pathId: fingerprint(document + '\0' + path),
            nodeId: exact?.nodeId,
            field,
            base: sent.base.get(path)?.value ?? null,
            incoming: sent.incoming.get(path)?.value ?? null,
            kept: kept?.get(path)?.value ?? null,
          };
        });
        record({
          kind: 'editor.merge',
          evidence: 'wire-clash',
          operationId,
          clashCount: rows.length,
          promptClash: rows.some((r) => r.field !== 'other'),
          fields: rows,
        });
      }
      record({ kind, operationId, phase: 'success', fileCount: op.writes.size, clashCount: clashes.length });
    }
  };
  function decoder(isServer) {
    const receiver = new Receiver({ isServer, maxPayload: MAX_FRAME_BYTES });
    receiver.on('error', () => record({ kind: 'bridge.capture_gap', reason: 'unsupported-frame' }));
    receiver.on('message', (data, binary) => {
      if (binary) return;
      try {
        const frame = parse(data.toString());
        if (frame && typeof frame === 'object') (isServer ? fromPage : fromBridge)(frame);
      } catch {
        record({ kind: 'bridge.capture_gap', reason: 'unsupported-message' });
      }
    });
    // ws unmasks in place. Never give the passive parser the buffer going to the peer.
    return (data) => {
      if (!receiver.destroyed && !receiver.writableEnded) receiver.write(Buffer.from(data));
    };
  }
  return { page: decoder(true), bridge: decoder(false) };
}

export function startRelay(publicPort, privatePort, directory) {
  const fd = openSync(
    join(directory, 'events-relay.jsonl'),
    constants.O_WRONLY | constants.O_CREAT | constants.O_EXCL,
    0o600,
  );
  let recording = true;
  const record = (event) => {
    if (!recording) return;
    try {
      writeSync(fd, JSON.stringify({ timestamp: Date.now(), ...event }) + '\n');
    } catch {
      recording = false;
      process.stderr.write('Local bridge trace could not be written.\n');
    }
  };
  const salt = randomBytes(32);
  const protectDigest = (value) => createHmac('sha256', salt).update(value).digest('hex');
  const fingerprint = (text) => protectDigest(createHash('sha256').update(text).digest('hex'));
  let connections = 0;
  const server = http.createServer((_req, res) => res.writeHead(404).end());
  server.on('upgrade', (request, client, clientHead) => {
    const host = request.headers.host;
    const hostCount = request.rawHeaders.filter(
      (key, i) => i % 2 === 0 && key.toLowerCase() === 'host',
    ).length;
    const listenerPort = server.address().port;
    if (
      hostCount !== 1 ||
      !['127.0.0.1:' + listenerPort, 'localhost:' + listenerPort].includes(host) ||
      !request.headers.origin
    ) {
      client.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n');
      return;
    }
    // The port is the sole header rewrite. Origin, subprotocols (including the one-time secret),
    // WebSocket key and extensions reach the real uip admission checks exactly as offered.
    const headers = [...request.rawHeaders];
    for (let i = 0; i < headers.length; i += 2)
      if (headers[i].toLowerCase() === 'host') headers[i + 1] = host.replace(/:\d+$/, ':' + privatePort);
    const upstream = http.request({
      hostname: '127.0.0.1',
      port: privatePort,
      path: request.url,
      method: request.method,
      headers,
      agent: false,
    });
    client.on('error', () => client.destroy());
    client.on('close', () => upstream.destroy());
    upstream.on('error', () => client.destroy());
    upstream.on('response', (res) => {
      res.resume();
      client.end('HTTP/1.1 ' + res.statusCode + ' Rejected\r\nConnection: close\r\n\r\n');
    });
    upstream.on('upgrade', (res, bridge, bridgeHead) => {
      if (client.destroyed) return bridge.destroy();
      bridge.on('error', () => client.destroy());
      bridge.on('close', () => client.destroy());
      client.on('close', () => bridge.destroy());
      const responseHeaders = [];
      for (let i = 0; i < res.rawHeaders.length; i += 2)
        responseHeaders.push(res.rawHeaders[i] + ': ' + res.rawHeaders[i + 1]);
      client.write(['HTTP/1.1 101 Switching Protocols', ...responseHeaders, '', ''].join('\r\n'));
      const connection = ++connections;
      const decode = res.headers['sec-websocket-extensions']
        ? null
        : observer(record, fingerprint, protectDigest, connection);
      record({ kind: 'bridge.capability', editorTrace: false, wireCapture: !!decode });
      if (decode) {
        client.on('data', decode.page);
        bridge.on('data', decode.bridge);
      }
      if (bridgeHead.length) {
        decode?.bridge(bridgeHead);
        client.write(bridgeHead);
      }
      if (clientHead.length) {
        decode?.page(clientHead);
        bridge.write(clientHead);
      }
      client.pipe(bridge);
      bridge.pipe(client);
    });
    upstream.end();
  });
  server.on('close', () => closeSync(fd));
  server.listen(publicPort, '127.0.0.1');
  return server;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [external, internal, directory] = process.argv.slice(2);
  const ports = [Number(external), Number(internal)];
  if (!directory || ports[0] === ports[1] || ports.some((p) => !Number.isInteger(p) || p < 1 || p > 65535))
    throw new Error('Expected distinct loopback ports and a trace directory.');
  startRelay(...ports, directory).once('listening', () => process.stdout.write('READY\n'));
}
