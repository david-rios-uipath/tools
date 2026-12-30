// Signs the e2e tester in to Automate on alpha and saves the browser session to /out/auth.json.
const {chromium} = require('/opt/driver/node_modules/playwright');

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({viewport: {width: 1280, height: 900}});
  const page = await context.newPage();
  try {
    await page.goto('https://maestro.alpha.uipath.com/new?connect=agent', {waitUntil: 'domcontentloaded'});
    // The page opens on sign-up: switch to sign-in first.
    await page.getByText('Have an account?').waitFor({timeout: 30000});
    await page.getByText('Sign in', {exact: true}).last().click();
    await page.getByText('Create account', {exact: true}).waitFor({state: 'hidden', timeout: 15000});
    await page.locator('input[type=email],input[name=email],input[name=username],#email').first().fill(process.env.E2E_EMAIL);
    const password = page.locator('input[type=password]').first();
    if (!(await password.isVisible().catch(() => false))) {
      await page.keyboard.press('Enter');
      await password.waitFor({timeout: 15000});
    }
    await password.fill(process.env.PLAYWRIGHT_PASSWORD);
    await password.press('Enter');
    const org = page.getByText('experiencestest', {exact: true}).first();
    await org.or(page.locator('#create-title')).first().waitFor({timeout: 40000});
    if (await org.isVisible()) await org.click();
    await page.waitForURL((u) => u.host === 'maestro.alpha.uipath.com', {timeout: 30000});
    await page.locator('#create-title').waitFor({timeout: 30000});
    await context.storageState({path: '/out/auth.json'});
    console.log('signed in');
  } catch (e) {
    console.log('sign-in failed:', e.message.split('\n')[0], 'at', page.url().split('?')[0]);
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
