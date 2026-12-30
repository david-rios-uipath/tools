// One run: sign uip in, pair the page with the bridge, wait for the agent, save what happened to /out.
const {chromium} = require('/opt/driver/node_modules/playwright');
const {spawn} = require('child_process');
const fs = require('fs');
const {signInUip} = require('/tmp/uip-login.js');

const HOST = 'https://maestro.alpha.uipath.com';
const TIMEOUT_MS = Number(process.env.TIMEOUT_S || 600) * 1000;
const T0 = Date.now();
const say = (...a) => console.log(((Date.now() - T0) / 1000).toFixed(1).padStart(6) + 's', ...a);
const ev = {};
const mark = (k) => { ev[k] = Date.now(); say(k); };
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

// Alpha answers bursts with a plain "Rate limit is exceeded. Try again in N seconds." page: wait and reload.
async function openPairing(page) {
  const code = page.getByText(/uip bridge connect \S+/).first();
  const limited = page.getByText(/Rate limit is exceeded/).first();
  for (let attempt = 1; ; attempt++) {
    await page.goto(HOST + '/new?connect=agent');
    await Promise.race([code.waitFor({timeout: 45000}), limited.waitFor({timeout: 45000})]).catch(() => {});
    if (!(await limited.isVisible().catch(() => false))) return code.innerText({timeout: 1000});
    if (attempt === 6) throw new Error('UiPath kept answering "Rate limit is exceeded" after 6 tries.');
    const after = Number((await limited.innerText()).match(/in (\d+) second/)?.[1] || 5);
    say('rate limited, retrying in', after + attempt, 's');
    await wait((after + attempt) * 1000);
  }
}

// The page's feature flags: values the platform served, plus any local overrides.
async function saveFlags(page) {
  const flags = await page.evaluate(() => Object.fromEntries(Object.keys(localStorage)
    .filter((k) => k.startsWith('flow:platform-flags') || k === 'flow:feature-flags')
    .map((k) => { try { return [k, JSON.parse(localStorage.getItem(k))]; } catch { return [k, null]; } }))).catch(() => null);
  if (flags) fs.writeFileSync('/out/flags.json', JSON.stringify(flags));
}

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({storageState: '/tmp/auth.json', viewport: {width: 1440, height: 900},
    recordVideo: {dir: '/out/video', size: {width: 1440, height: 900}}});
  // Without this the page can't reach the bridge on 127.0.0.1 and waits forever.
  await context.grantPermissions(['local-network-access']);
  let bridge, page, live;
  const shot = (name) => page && page.screenshot({path: '/out/' + name}).catch(() => {});
  try {
    await signInUip(context);
    mark('uip_signed_in');
    page = await context.newPage();
    const line = await openPairing(page);
    mark('page_ready');
    live = setInterval(() => shot('live.png'), 5000);
    const env = {...process.env, PATH: '/tmp/shim:' + process.env.PATH};
    bridge = spawn('uip', ['--profile', 'bench', 'bridge', 'connect', line.match(/connect (\S+)/)[1], '--agent', 'claude'],
      {env, cwd: '/home/node', stdio: ['ignore', fs.openSync('/out/bridge.log', 'w'), fs.openSync('/out/bridge.err', 'w')]});
    const ended = new Promise((ok) => bridge.on('exit', (code) => ok(code)));
    await page.waitForURL(/\/automations\/[^/]+\/edit/, {timeout: 60000});
    mark('automation_opened');
    ev.url = page.url();
    say('automation', ev.url); // kept in run.log too, so an interrupted run's automation can still be found
    const exit = await Promise.race([ended, wait(TIMEOUT_MS).then(() => 'timeout')]);
    mark('agent_ended');
    if (exit === 'timeout') { ev.error = 'The agent went past its time limit.'; delete ev.agent_ended; }
    else ev.exit = exit;
    await wait(3000);
    await shot('final.png');
    await saveFlags(page);
  } catch (e) {
    ev.error = e.message.split('\n')[0].slice(0, 400);
    say('FAILED', ev.error);
    await shot('final.png');
  } finally {
    clearInterval(live);
    if (bridge && bridge.exitCode === null) bridge.kill();
    fs.writeFileSync('/out/events.json', JSON.stringify(ev));
    const video = page && page.video();
    await context.close();
    if (video) await video.saveAs('/out/video.webm').catch(() => {});
    fs.rmSync('/out/video', {recursive: true, force: true});
    await browser.close();
    process.exit(0); // the time-limit timer would otherwise keep the container up for the full limit
  }
})();
