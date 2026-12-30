// Executed by Node in the child process tree of a recorded Flow CLI invocation.
// Do no filesystem work for other entry points, including the uip launcher.
const entry = process.argv[1] ?? '';
if (entry.endsWith('/dist/cli/index.js') && process.env.AGENT_DIAGNOSE_TRACE_DIR) {
  try {
    const fs = require('node:fs');
    const path = require('node:path');
    const crypto = require('node:crypto');
    const runtime = fs.realpathSync(entry);
    const root = path.resolve(path.dirname(runtime), '../..');
    const family = process.argv[2];
    const verb = process.argv[3];
    if (runtime === path.join(root, 'dist/cli/index.js') &&
        family === 'flow' && ['check', 'compile', 'decompile', 'merge'].includes(verb)) {
      const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
      const parent = process.env.AGENT_DIAGNOSE_PARENT_ID;
      if (pkg.name === '@uipath/maestro-builder-sdk' && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(parent ?? '')) {
        const base = {
          component: 'sdk', operation: family + ' ' + verb, operationId: crypto.randomUUID(),
          parentOperationId: parent,
        };
        // Report the release number only; prerelease/build suffixes can contain user data.
        const version = /^(\d{1,8}\.\d{1,8}\.\d{1,8})(?:[-+]|$)/.exec(pkg.version);
        if (version) base.sdkVersion = version[1];
        const file = path.join(process.env.AGENT_DIAGNOSE_TRACE_DIR, 'events-' + process.pid + '.jsonl');
        function record(fields) {
          try {
            const fd = fs.openSync(file, fs.constants.O_WRONLY | fs.constants.O_APPEND |
              fs.constants.O_CREAT | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK, 0o600);
            try {
              if (fs.fstatSync(fd).isFile()) fs.writeSync(fd, JSON.stringify({timestamp: Date.now(), ...base, ...fields}) + '\n');
            } finally { fs.closeSync(fd); }
          } catch { /* A failed local recording cannot affect an SDK result. */ }
        }
        record({kind: 'start'});
        process.env.AGENT_DIAGNOSE_PARENT_ID = base.operationId;
        process.once('exit', code => record({kind: 'end', exitCode: code}));
      }
    }
  } catch { /* A changed SDK layout disables this probe. */ }
}
