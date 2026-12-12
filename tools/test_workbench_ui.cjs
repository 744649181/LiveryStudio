// Run with Node 18+, Playwright on NODE_PATH, and Microsoft Edge installed.
// node tools/test_workbench_ui.cjs "<portable folder>/战争雷霆涂装工作室.exe"
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');
const { chromium } = require('playwright');

async function freePort() {
  const socket = net.createServer();
  socket.listen(0, '127.0.0.1');
  await once(socket, 'listening');
  const { port } = socket.address();
  await new Promise(resolve => socket.close(resolve));
  return port;
}

async function footerLanguageMenu(page) {
  const label = { name: '界面语言 / Interface language', exact: true };
  assert.equal(await page.getByRole('combobox', label).count(), 1);
  const footer = page.locator('footer');
  const menu = footer.getByRole('combobox', label);
  assert(await menu.isVisible(), 'Language selection belongs in the status bar.');
  const bounds = await menu.boundingBox();
  const bar = await footer.boundingBox();
  const main = await page.locator('main').boundingBox();
  const { width, height } = page.viewportSize();
  assert(bounds.x + bounds.width >= width - 24 && bounds.x + bounds.width <= width);
  assert(bounds.y >= bar.y && bounds.y + bounds.height <= height);
  assert(main.y + main.height <= bar.y + 1 && bar.height <= 28 && Math.abs(bar.y + bar.height - height) <= 1);
  return menu;
}

async function exercise(page) {
  const button = (name, scope = page) => scope.getByRole('button', { name, exact: true });
  const languages = await footerLanguageMenu(page);
  assert.equal(await languages.inputValue(), 'auto');
  const boot = () => page.evaluate(async () => (await fetch('/api/bootstrap')).json());
  const initial = await boot();
  const htmlLang = () => page.locator('html').getAttribute('lang');
  assert.equal(await htmlLang(), initial.language === 'zh' ? 'zh-CN' : 'en');
  await languages.selectOption('en');
  await button('File').waitFor();
  await page.getByLabel('Vehicle livery viewport', { exact: true }).waitFor();
  assert(await button('Layer stack (0)').isVisible());
  assert.equal(await htmlLang(), 'en');
  const controlsOverlap = await page.locator('header').evaluate(header => {
    const rects = [...header.querySelectorAll('button, input, select')]
      .filter(el => el.getClientRects().length).map(el => el.getBoundingClientRect());
    return rects.some((r, i) => i > 0 && r.left < rects[i - 1].right - 1);
  });
  assert(!controlsOverlap, 'The English toolbar controls overlap at minimum window width.');
  assert.match(await page.locator('footer').innerText(), /Ready/);
  const presets = page.getByRole('textbox', { name: 'Filter presets' });
  await presets.fill('meander');
  await page.getByTitle('Place “Meander border” on the vehicle', { exact: true }).waitFor();
  await presets.fill('');
  await button('Workbench settings').click();
  const englishSettings = page.getByRole('dialog', { name: 'Workbench settings', exact: true });
  assert(await button('Custom model', englishSettings).isVisible());
  await page.keyboard.press('Escape');
  assert.deepEqual((await boot()).project, initial.project);
  await page.reload();
  await button('Layer stack (0)').waitFor();
  assert.equal(await languages.inputValue(), 'en');
  await languages.selectOption('auto');
  await page.waitForFunction(() => !document.getElementById('interface-language').disabled);
  assert.equal(await htmlLang(), initial.language === 'zh' ? 'zh-CN' : 'en');
  await languages.selectOption('zh');
  await button('文件').waitFor();
  const first = button('边条_回纹.png');
  const second = button('标签_危险三角.png');
  const row = second.locator('..');
  const decal = button('贴花', row);
  const tile = button('底纹', row);
  const pressed = async (locator, value) =>
    assert.equal(await locator.getAttribute('aria-pressed'), String(value), await locator.textContent());
  const layerCount = n => button(`图层堆栈 (${n})`).waitFor();

  await layerCount(0);
  await first.click();
  await pressed(first, true);
  await languages.selectOption('en');
  await button('File').waitFor();
  await pressed(first, true);
  assert.match(await page.locator('footer').innerText(), /Selected.*边条_回纹\.png/);
  await languages.selectOption('zh');
  await button('文件').waitFor();
  await first.click();
  await pressed(first, false);
  await first.click();
  await second.click();
  await pressed(first, false);
  await pressed(second, true);
  await pressed(decal, false);
  await pressed(tile, false);
  await decal.click();
  await pressed(decal, true);
  await tile.click();
  await pressed(decal, false);
  await pressed(tile, true);
  await tile.click();
  await pressed(tile, false);
  await pressed(second, true);
  await layerCount(0);

  await decal.click();
  const file = button('文件');
  await file.click();
  await page.keyboard.press('Tab');
  assert(await button('新建 PLZ-05 空白工程').evaluate(el => el === document.activeElement));
  await page.keyboard.press('Escape');
  assert.equal(await file.getAttribute('aria-expanded'), 'false');
  assert(await file.evaluate(el => el === document.activeElement));
  await pressed(decal, true);

  const settings = button('工作台设置');
  await settings.click();
  const dialog = page.getByRole('dialog', { name: '工作台设置' });
  await dialog.waitFor();
  await page.keyboard.press('Tab');
  assert(await dialog.evaluate(el => el.contains(document.activeElement)));
  await page.keyboard.press('Escape');
  await dialog.waitFor({ state: 'hidden' });
  assert(await settings.evaluate(el => el === document.activeElement));
  await pressed(decal, true);
  await page.keyboard.press('Escape');
  await pressed(decal, false);
  await pressed(second, false);
  assert.match(await page.locator('footer').innerText(), /已取消放置/);

  const canvas = page.getByLabel('载具涂装视口', { exact: true });
  const { width, height } = await canvas.boundingBox();
  // Both clicks use the same point on the turret in the default PLZ-05 view.
  const position = { x: Math.round(width * 0.40), y: Math.round(height * 0.57) };
  await canvas.click({ position });
  await layerCount(0);
  await decal.click();
  await canvas.click({ position });
  await layerCount(1);
  await pressed(decal, false);
  assert.match(await row.innerText(), /引用\s*1\s*次/);

  const feather = page.getByRole('slider', { name: /四周统一羽化/ });
  const before = Number(await feather.inputValue());
  async function checkFeather(action, expected) {
    const synced = page.waitForResponse(r => r.url().endsWith('/api/project/sync') && r.ok()
      && r.request().postDataJSON().project.nodes[0]?.feather?.[0] === expected / 100);
    await action();
    await synced;
    assert.equal(Number(await feather.inputValue()), expected);
  }
  await checkFeather(() => feather.press('ArrowRight'), before + 1);
  await feather.blur();
  await checkFeather(() => page.keyboard.press('Control+z'), before);
  await checkFeather(() => page.keyboard.press('Control+y'), before + 1);
  console.log('PASS range keyboard change, undo and redo synced with engine.');
}

async function withEngine(exe, temp, check) {
  const port = await freePort();
  const url = `http://127.0.0.1:${port}`;
  const engine = spawn(exe, ['--engine', '--port', String(port)], {
    cwd: path.dirname(exe), windowsHide: true, stdio: 'ignore',
    env: { ...process.env, LOCALAPPDATA: temp, WT_LIVERY_STUDIO_SETTINGS: path.join(temp, 'settings.json'),
      LIVERY_STUDIO_SESSION_DIR: path.join(temp, 'sessions') },
  });
  const exited = new Promise(resolve => engine.once('close', resolve));
  let launchError;
  engine.once('error', err => { launchError = err; });
  try {
    const deadline = Date.now() + 60000;
    while (true) {
      if (launchError) throw launchError;
      assert.equal(engine.exitCode, null, 'The portable engine exited during startup.');
      if (await fetch(url + '/api/health', { signal: AbortSignal.timeout(2000) }).then(r => r.ok).catch(() => false)) break;
      assert(Date.now() < deadline, 'Timed out waiting for the portable engine.');
      await delay(250);
    }
    await check(url);
  } finally {
    if (engine.exitCode === null && engine.signalCode === null) engine.kill();
    await exited;
  }
}

async function run() {
  assert(process.argv[2], 'Pass the path to the portable EXE.');
  const exe = fs.realpathSync(process.argv[2]);
  const root = path.dirname(exe);
  const version = fs.readFileSync(path.join(root, 'VERSION.txt'), 'utf8').trim();
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'livery-workbench-ui-'));
  let browser;
  try {
    browser = await chromium.launch({
      channel: 'msedge', args: ['--enable-unsafe-swiftshader', '--use-angle=swiftshader'],
    });
    await withEngine(exe, temp, async url => {
      const health = await fetch(url + '/api/health');
      assert.equal((await health.json()).version, version);
      for (const name of ['边条_回纹.png', '标签_危险三角.png']) {
        const response = await fetch(url + '/api/asset/import_path', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: path.join(root, 'assets', 'elements', name) }),
        });
        assert(response.ok, await response.text());
      }
      const page = await browser.newPage({ viewport: { width: 1024, height: 720 } });
      await page.route('**/api/bootstrap', r => r.abort('connectionrefused'), { times: 1 });
      const textures = page.waitForResponse(r => r.url().includes('/api/texture/template/') && r.ok(), { timeout: 90000 });
      await Promise.all([textures, page.goto(url)]);
      await page.waitForFunction(() => !document.querySelector('footer .animate-pulse'), null, { timeout: 90000 });
      await exercise(page);
      await page.context().setOffline(true);
      const warning = page.getByRole('alert').filter({ hasText: '自动重连' });
      await warning.waitFor({ timeout: 8000 });
      const slider = page.getByRole('slider', { name: /四周统一羽化/ });
      const failedSync = page.waitForEvent('requestfailed', r => r.url().endsWith('/api/project/sync'));
      await slider.press('ArrowRight');
      await failedSync;
      assert.equal(await slider.inputValue(), '2');
      await page.context().setOffline(false);
      await warning.waitFor({ state: 'hidden', timeout: 10000 });
      await page.getByRole('button', { name: '图层堆栈 (1)', exact: true }).waitFor();
      assert.equal(await slider.inputValue(), '2');
      const synced = await (await fetch(url + '/api/bootstrap')).json();
      assert.deepEqual(synced.project.nodes[0].feather, [.02, .02, .02, .02]);
      console.log('PASS bootstrap retry, offline edit and automatic reconnect preserved the layer and synced 2% feather.');
      await page.getByLabel('界面语言 / Interface language').selectOption('en');
      await page.getByRole('button', { name: 'Layer stack (1)', exact: true }).waitFor();
      await page.close();
    });
    await withEngine(exe, temp, async url => {
      const page = await browser.newPage({ locale: 'zh-CN', viewport: { width: 1480, height: 920 } });
      await page.route('**/api/bootstrap', r => r.abort('connectionrefused'), { times: 5 });
      await page.goto(url);
      const retry = page.getByRole('button', { name: '重新连接' });
      await retry.waitFor({ timeout: 12000 });
      assert.match(await page.locator('body').innerText(), /关闭此窗口并重新打开工作台/);
      await retry.click();
      console.log('PASS bounded automatic startup retries and manual reconnect.');
      await page.getByRole('button', { name: 'Layer stack (0)', exact: true }).waitFor();
      const languages = await footerLanguageMenu(page);
      assert.equal(await languages.inputValue(), 'en');
      assert.equal(await page.title(), 'War Thunder Livery Studio ' + version);
    });
    console.log('PASS (Edge): automatic language, live switching, restart, asset selection, placement and layout.');
  } finally {
    try {
      if (browser) await browser.close();
    } finally {
      fs.rmSync(temp, { recursive: true, force: true, maxRetries: 3 });
    }
  }
}

run().catch(err => { console.error(err); process.exitCode = 1; });
