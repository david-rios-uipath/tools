// Deletes the solutions named in DELETE_IDS (and nothing else), then lists to confirm. Writes /out/deleted.json.
const {chromium} = require('/opt/driver/node_modules/playwright');
const {execFileSync} = require('child_process');
const fs = require('fs');
const {signInUip} = require('/tmp/uip-login.js');

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const ids = JSON.parse(process.env.DELETE_IDS || '[]');
const uip = (...args) => execFileSync('uip', ['--profile', 'bench', ...args, '--output', 'json'], {encoding: 'utf8', timeout: 60000});

(async () => {
  const result = Object.fromEntries(ids.map((id) => [id, false]));
  try {
    if (!ids.every((id) => UUID.test(id))) throw Error('refusing an ID that is not a solution ID');
    const browser = await chromium.launch();
    try {
      await signInUip(await browser.newContext({storageState: '/tmp/auth.json'}));
    } finally {
      await browser.close();
    }
    const ok = {};
    for (const id of ids) {
      try { ok[id] = JSON.parse(uip('solution', 'delete', id, '--yes')).Result === 'Success'; }
      catch (e) { console.log('delete failed', id, String(e.stdout || e.message).slice(0, 300)); }
    }
    // Deleted only when the CLI said so and the list no longer has it.
    const listed = uip('solution', 'list', '--limit', '200');
    for (const id of ids) result[id] = Boolean(ok[id]) && !listed.includes(id);
  } catch (e) {
    console.log('FAILED', e.message.split('\n')[0]);
  }
  fs.writeFileSync('/out/deleted.json', JSON.stringify(result));
  process.exit(0); // the sign-in timers would otherwise hold the container open
})();
