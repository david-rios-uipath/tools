// Offline integration check against an installed uip. Only the editor and coding
// agent are stand-ins; the relay, CLI, workspace sync and report reader are real.
import assert from 'node:assert/strict';
import { randomBytes } from 'node:crypto';
import { spawn, execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { createServer } from 'node:net';
import { join } from 'node:path';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import WebSocket from 'ws';

const root = fileURLToPath(new URL('.', import.meta.url));
const scratch = mkdtempSync(join('/tmp', 'ad-smoke-'));
const code = randomBytes(16).toString('base64url');
const env = {...process.env, XDG_STATE_HOME:scratch, CLAUDE_CONFIG_DIR:join(scratch,'claude'),
  CODEX_HOME:join(scratch,'codex'), PATH:scratch+':'+process.env.PATH, TMPDIR:scratch};
const reservation = createServer().listen(0,'127.0.0.1');
await once(reservation,'listening');
const port = reservation.address().port;
await new Promise(resolve=>reservation.close(resolve));
const transcript = join(scratch,'test.jsonl');
writeFileSync(join(scratch,'claude'), `#!/usr/bin/env python3
import datetime,json,pathlib,subprocess,time
def row(kind, **data):
 with open(${JSON.stringify(transcript)},'a') as f: print(json.dumps(dict(type=kind,timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(),sessionId="smoke",cwd=str(pathlib.Path.cwd()),**data)),file=f)
row('user',message={'content':'add an inline agent and an end node'})
subprocess.run(['uip','maestro','flow','merge','--help'], stdout=subprocess.DEVNULL, check=True)
p=pathlib.Path('demo.flow')
doc=json.loads(p.read_text())
doc['nodes'].extend([{'id':'agent','inputs':{'systemPrompt':'local fixture'}},{'id':'end'}])
p.write_text(json.dumps(doc))
for i in range(120):
 if 'editor fixture' in p.read_text(): break
 time.sleep(.1)
else: raise SystemExit('working copy did not receive merged value')
row('system',subtype='turn_duration',durationMs=1000)
`,{mode:0o700});
const proc = spawn('python3',[join(root,'diagnose.py'),'record',code,'--port',String(port),'--agent','claude'],{env,stdio:['ignore','pipe','pipe']});
let output='';
proc.stdout.on('data',data=>output+=data);
proc.stderr.on('data',data=>output+=data);
const exited = once(proc,'exit');
let ws;
const timeout = setTimeout(()=>proc.kill('SIGTERM'),25000);
try {
  for (let i=0;i<80;i++) {
    ws = new WebSocket('ws://127.0.0.1:'+port,['uip-agent-bridge.v1','secret.'+code],{origin:'http://localhost'});
    try { await once(ws,'open'); break; } catch { await delay(100); }
  }
  assert.equal(ws.readyState,WebSocket.OPEN,output.replaceAll(code,"[code]"));
  const name='demo.flow';
  let content=JSON.stringify({nodes:[{id:'start'}]});
  ws.on('error',()=>{});
  ws.on('message',raw=>{
    const msg=JSON.parse(raw);
    if(msg.method!=='_editor/tools_call') return;
    let result;
    if(msg.params.name==='read-project') result={document:name,files:[{path:name,content}]};
    else if(msg.params.name==='write-files') {
      const incoming=msg.params.args.files.find(f=>f.path===name);
      if (!incoming) result={files:[],clashes:[]};
      else {
        content=incoming.content.replace('local fixture','editor fixture');
        result={files:[{path:name,content}],clashes:['nodes[agent].inputs.systemPrompt']};
      }
    } else return;
    ws.send(JSON.stringify({jsonrpc:'2.0',id:msg.id,result:{result}}));
  });
  ws.send(JSON.stringify({gateway:'pair',host:'Fixture',context:'',contract:{ops:['_editor/tools_list','_editor/tools_call']}}));
  const [exit]=await exited;
  assert.equal(exit,0,output.replaceAll(code,'[pairing code]'));
  const report=JSON.parse(execFileSync('python3',[join(root,'diagnose.py'),'show',transcript,'--json'],{env}));
  const events=[...report.session_events,...report.turns.flatMap(t=>t.events)];
  for(const kind of ['bridge.start','bridge.read','bridge.write','editor.merge','start','end']) assert(events.some(e=>e.kind===kind),kind);
  assert(!JSON.stringify(events).includes('editor fixture'));
  assert(!JSON.stringify(events).includes(code));
  console.log('Verified paired bridge capture, CLI invocation, merge conflict, and historical report.');
} finally {
  clearTimeout(timeout);
  ws?.terminate();
  if(proc.exitCode===null && proc.signalCode===null) {proc.kill('SIGTERM');await exited;}
  rmSync(scratch,{recursive:true,force:true});
}
