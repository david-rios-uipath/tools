import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const moduleId = 'virtual:agent-diagnose-portal';
const importRuntime = `import * as diagnosis from '${moduleId}';\n`;
const reply =
  'reply({ result: call.name ? { result: await callAgentTool(call.name, call.args ?? {}) } : { tools: listAgentTools() } });';
const merge = 'async (text) => (merged = mergeFlows(text, content, base)).text';
const targets = [
  [
    'packages/agent-bridge/src/bridgeConnection.ts',
    '48bd71a8ac40f14053c9361508e1604a36fb07dffb3a48e97c2588e5573b0632',
    [
      [
        "this.set({ status: 'connected',",
        "diagnosis.connected(this.socket);\n    this.set({ status: 'connected',",
      ],
      ['socket?.close(code);', 'diagnosis.disconnected(socket);\n    socket?.close(code);'],
      [
        'socket.onclose = ({ code: closeCode }: CloseEvent) => {',
        'socket.onclose = ({ code: closeCode }: CloseEvent) => {\n      diagnosis.disconnected(socket);',
      ],
      [
        "// A request this page doesn't serve:",
        "let diagnosisContext;\n    // A request this page doesn't serve:",
      ],
      [
        reply,
        `if (call.name === 'write-files') diagnosisContext = diagnosis.start(socket, call.args);
      const result = call.name ? {result: await callAgentTool(call.name, call.args ?? {})} : {tools: listAgentTools()};
      reply({result, ...(diagnosisContext && await diagnosis.envelope(diagnosisContext))});`,
      ],
      [
        'reply({ error: { code: -32603,',
        'reply({ ...(diagnosisContext && await diagnosis.envelope(diagnosisContext)), error: { code: -32603,',
      ],
    ],
  ],
  [
    'packages/ub-host/src/agent-tools/fileSyncTools.ts',
    '6f5b748f8eee630b4cb4d6ab45fcca99955c5e74433dbad338ce3fcd87e78872',
    [
      [
        'access().writeFile(file.path, file.content)',
        'access().writeFile(file.path, file.content, diagnosis.context(args))',
      ],
      [
        'access().write(document.content, document.base)',
        'access().write(document.content, document.base, diagnosis.context(args))',
      ],
    ],
  ],
  [
    'packages/portal/src/features/agent-bridge/useAgentBridge.ts',
    '60b7e90f2fff95a2624c15dffef815cb58429ba66f799a1e7f6447bf94771eca',
    [
      ['writeFile: async (path, content)', 'writeFile: async (path, content, diagnostic)'],
      ['new Set([source])', 'diagnosis.tag(new Set([source]), diagnostic)'],
      ['write: async (content, base)', 'write: async (content, base, diagnostic)'],
      [
        merge,
        `diagnosis.tag(async (text) => {
          merged = mergeFlows(text, content, base);
          diagnosis.observe(diagnostic, 'editor.merge', 'three-way-merge', text, merged.text, base, content);
          return merged.text;
        }, diagnostic)`,
      ],
    ],
  ],
  [
    'packages/portal/src/features/editor/EditorView.tsx',
    '56b1be02866bedb3fcfd603314fa26fc77d1edce8181c9091c439da7a1857289',
    [
      [
        'next = reloaded.text;',
        `next = reloaded.text;
            diagnosis.observe(diagnosis.context(transform), 'editor.reload', 'new-agent-hydration', rewritten, next);`,
      ],
      [
        'if (next.text !== latest.current) showAgentEdit(next.text);',
        `const before = latest.current;
          if (next.text !== latest.current) showAgentEdit(next.text);
          diagnosis.observe(diagnosis.context(sources), 'editor.reload', 'bridge-companion', before, latest.current);`,
      ],
    ],
  ],
  [
    'packages/portal/src/features/editor/useExternalAgentEdits.ts',
    '41feb4e173ef796ce5565fa9a19dc6f103036fb4dc30b164b48058990196d084',
    [
      [
        'if (next.text !== text) show(next.text);',
        'if (next.text !== text) { show(next.text); diagnosis.ambientReload(text, latest.current); }',
      ],
    ],
  ],
  [
    'packages/canvas/src/components/properties-panel/prompt-editor/PromptEditorField.tsx',
    'cb4bef750cf76fe90bd9d48d58b52e351eabd59f5a5483f68d32d38bb4d52cde',
    [
      [
        'import { useTranslation }',
        "import { useCanvasSelection } from '../../../context/SelectionContext';\nimport { useTranslation }",
      ],
      [
        'const { t } = useTranslation(CANVAS_NAMESPACE);',
        'const { selectedNodeId } = useCanvasSelection();\n  const { t } = useTranslation(CANVAS_NAMESPACE);',
      ],
      [
        '<FormField>',
        '<FormField onInputCapture={(event) => diagnosis.gesture(event, selectedNodeId, field?.name)}>',
      ],
    ],
  ],
];

function digest(text) {
  return createHash('sha256').update(text).digest('hex');
}

export function portalPlugin(root, warn = console.warn) {
  // These unmodified modules carry the identity of the tagged request or implement the merge.
  const guards = [
    [
      'packages/agent-bridge/src/registry.ts',
      '61374eeb482f99af757b430832bfba667a4fe9dda8e95768286be69233e05051',
      [],
    ],
    [
      'packages/portal/src/workspace/editorBridge.ts',
      'b715b0a826fbb436d4be6188118396e76d5b6cd17bae05e78344835c926af9d2',
      [],
    ],
    [
      'packages/portal/src/features/agent-bridge/flowMerge.ts',
      '73087a6316c1f69e279ab5f315d663ebb06fcae9fa6a494f23ee5e1e8cd68de2',
      [],
    ],
  ];
  const files = new Map(
    [...targets, ...guards].map(([name, hash, edits]) => [resolve(root, name), { hash, edits }]),
  );
  let enabled = false;
  function check() {
    for (const [file, { hash }] of files) {
      try {
        if (digest(readFileSync(file)) === hash) continue;
      } catch {
        /* Report missing and unsupported sources identically. */
      }
      warn(
        `Browser diagnostics disabled: unsupported source ${file}. Bridge-level tracing remains available.`,
      );
      return false;
    }
    return true;
  }
  return {
    name: 'agent-diagnose-portal',
    apply: 'serve',
    enforce: 'pre',
    configResolved() {
      enabled = check();
    },
    async handleHotUpdate({ file, server }) {
      // Restore ordinary modules atomically if a source changes while this server is running.
      if (files.has(file) && check() !== enabled) {
        await server.restart();
        return [];
      }
    },
    resolveId(id) {
      if (id === moduleId) return '\0' + moduleId;
    },
    load(id) {
      if (id === '\0' + moduleId)
        return readFileSync(new URL('./portal-runtime.mjs', import.meta.url), 'utf8');
    },
    transform(code, id) {
      const file = files.get(id.split('?')[0]);
      if (!enabled || !file) return;
      if (digest(code) !== file.hash) {
        enabled = false;
        warn(
          `Browser diagnostics stopped for changed source ${id}. Restart after restoring a supported checkout.`,
        );
        return;
      }
      if (!file.edits.length) return;
      for (const [needle, replacement] of file.edits) {
        if (code.split(needle).length !== 2)
          throw new Error('Unsupported browser instrumentation anchor: ' + needle);
        code = code.replace(needle, () => replacement);
      }
      return { code: importRuntime + code, map: null };
    },
  };
}
