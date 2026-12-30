// Can the Automate page reach a local port at all? Tries three browser setups against a dummy local server.
const {chromium}=require('/opt/driver/node_modules/playwright');const {WebSocketServer}=require('/opt/driver/node_modules/ws');
new WebSocketServer({host:'127.0.0.1',port:47613,handleProtocols:p=>[...p][0]});
const tryIt=async(name,launch,perm)=>{const b=await chromium.launch(launch);const c=await b.newContext({storageState:'/tmp/auth.json'});
 let g='';if(perm)await c.grantPermissions(perm).catch(e=>g=' (grant refused: '+e.message.split('\n')[0].slice(0,80)+')');
 const p=await c.newPage();await p.goto('https://maestro.alpha.uipath.com/new',{waitUntil:'domcontentloaded'});
 const r=await p.evaluate(()=>new Promise(ok=>{const w=new WebSocket('ws://127.0.0.1:47613',['uip-agent-bridge.v1']);w.onopen=()=>ok('open');w.onerror=()=>ok('blocked');setTimeout(()=>ok('timeout'),8000)}));
 console.log(name+':',r+g);await b.close()};
(async()=>{await Promise.all([tryIt('default',{}),tryIt('permission granted',{},['local-network-access']),tryIt('feature off',{args:['--disable-features=LocalNetworkAccessChecks']})]);process.exit(0)})();
