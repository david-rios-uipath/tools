// Loaded only in the optional, instrumented Vite dev server.
const contexts = new WeakMap();
const allowed = new Set(['systemPrompt', 'userPrompt']);
const encoder = new TextEncoder();
let currentSocket;
let recent = [];

export function connected(socket) {
  if (socket !== currentSocket) {
    recent = [];
    currentSocket = socket;
  }
}

export function disconnected(socket) {
  if (socket === currentSocket) connected(undefined);
}

export function start(socket, args) {
  if (!args || socket !== currentSocket) return;
  const pending = recent;
  recent = [];
  contexts.set(args, pending);
  return pending;
}

export function context(value) {
  return contexts.get(value);
}

export function tag(value, pending) {
  if (pending) contexts.set(value, pending);
  return value;
}

async function fingerprint(value) {
  const bytes = encoder.encode(JSON.stringify(value));
  const hash = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(hash), (n) => n.toString(16).padStart(2, '0')).join('');
}

function nodes(text) {
  if (text === undefined) return new Map();
  const parsed = JSON.parse(text);
  if (!Array.isArray(parsed.nodes)) throw new Error('Unsupported Flow schema');
  return new Map(parsed.nodes.filter((n) => n && typeof n.id === 'string').map((n) => [n.id, n.inputs]));
}

async function changedFields(snapshots) {
  const versions = Object.entries(snapshots)
    .filter(([, value]) => value !== undefined)
    .map(([label, value]) => [label, nodes(value)]);
  const ids = new Set(versions.flatMap(([, items]) => [...items.keys()]));
  const fields = [];
  for (const id of ids) {
    for (const field of allowed) {
      const values = versions.map(([key, items]) => [key, items.get(id)?.[field]]);
      if (new Set(values.map(([, v]) => JSON.stringify(v))).size <= 1) continue;
      if (fields.length === 128) break;
      fields.push(
        Promise.all([
          fingerprint(id),
          ...values.map(async ([key, v]) => (v === undefined ? [] : [key, await fingerprint(v)])),
        ]).then(([nodeId, ...pairs]) => ({
          nodeId,
          field,
          ...Object.fromEntries(pairs.filter((p) => p.length)),
        })),
      );
    }
    if (fields.length === 128) break;
  }
  return Promise.all(fields);
}

function enqueue(pending, operation, source, makeFields) {
  if (!pending) return;
  // Leave room for the request's own reload/merge even after a long typing session.
  if (pending === recent && pending.length >= 16) pending.shift();
  if (pending.length >= 64) return;
  const timestamp = Date.now();
  pending.push(
    Promise.resolve()
      .then(makeFields)
      .then((fields) => ({ operation, source, timestamp, fields }))
      .catch(() => null),
  );
}

export function observe(pending, operation, source, before, after, base, agent) {
  enqueue(pending, operation, source, () => changedFields({ before, after, base, agent }));
}

export function ambientReload(before, after) {
  if (currentSocket) observe(recent, 'editor.reload', 'local-folder-poll', before, after);
}

export function gesture(event, id, field) {
  // No inference from a React value callback, AI edit, debounce, or hydration.
  if (
    currentSocket &&
    event.nativeEvent?.isTrusted &&
    event.target?.isContentEditable &&
    id &&
    allowed.has(field)
  )
    enqueue(recent, 'ui.gesture', 'trusted-input', async () => [{ nodeId: await fingerprint(id), field }]);
}

export async function envelope(pending) {
  if (!pending) return {};
  const events = (await Promise.all(pending)).filter(Boolean);
  return { __agentDiagnose: { version: 1, events } };
}
