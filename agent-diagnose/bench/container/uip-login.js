// Signs uip in with the saved browser session: uip prints a sign-in link, the signed-in page completes it.
const {spawn} = require('child_process');
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

function signInUip(context) {
  const login = spawn('uip', ['login', '--profile', 'bench', '--authority', 'https://alpha.uipath.com',
    '--organization', 'experiencestest', '--tenant', 'DefaultTenant', '--no-browser'], {stdio: ['ignore', 'pipe', 'pipe']});
  let text = '';
  const url = new Promise((ok, no) => {
    const on = (d) => { text += d; const m = text.match(/UIPATH_AUTH_URL (\S+)\s/); if (m) ok(m[1]); };
    login.stdout.on('data', on); login.stderr.on('data', on);
    setTimeout(() => no(Error('uip login printed no sign-in link: ' + text.slice(0, 300))), 30000);
  });
  const done = new Promise((ok) => login.on('exit', ok));
  return (async () => {
    const page = await context.newPage();
    await page.goto(await url).catch(() => {});
    const code = await Promise.race([done, wait(45000).then(() => 'timeout')]);
    if (code !== 0) throw Error('uip login did not finish (' + code + ') at ' + page.url().split('?')[0]);
    await page.close();
  })();
}

module.exports = {signInUip};
