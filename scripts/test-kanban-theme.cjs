// Run only against a fresh, disposable board bound to loopback.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const url = new URL(process.env.DM_BOARD_TEST_URL || 'http://127.0.0.1:19127/');
assert.equal(url.protocol, 'http:');
assert.equal(url.hostname, '127.0.0.1');

async function run() {
  const browser = await chromium.launch({
    headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined,
  });
  try {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, colorScheme: 'light' });
    const page = await context.newPage();
    const errors = [];
    const mutations = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => { if (request.method() === 'POST') mutations.push(request.url()); });
    const tasks = () => page.request.get(new URL('/api/tasks', url).href).then(r => r.json());
    assert.deepEqual(await tasks(), []);
    for (const name of ['Проверить экран настроек', 'Подготовить релиз', 'Заметки к документации']) {
      assert.equal((await page.request.post(new URL('/api/add/' + encodeURIComponent(name), url).href)).status(), 200);
    }
    const initial = await tasks();
    let res = await page.request.post(new URL('/api/move/' + initial[1].id + '/doing', url).href);
    assert.equal(res.status(), 200);
    res = await page.request.post(new URL('/api/move/' + initial[2].id + '/done', url).href);
    assert.equal(res.status(), 200);
    const seeded = await tasks();
    await page.goto(url.href);
    await page.locator('.card').last().waitFor();
    const theme = page.getByLabel('Тема', { exact: true });
    const palette = () => page.locator('html').evaluate(el => ({
      value: el.dataset.boardTheme, scheme: getComputedStyle(el).colorScheme,
      background: getComputedStyle(document.body).backgroundColor,
    }));
    assert.equal(await theme.inputValue(), 'system');
    assert.deepEqual(await palette(), { value: 'light', scheme: 'light', background: 'rgb(255, 255, 255)' });
    if (process.env.DM_BOARD_THEME_LIGHT) await page.screenshot({ path: process.env.DM_BOARD_THEME_LIGHT, animations: 'disabled' });

    await page.emulateMedia({ colorScheme: 'dark' });
    await page.waitForFunction(() => document.documentElement.dataset.boardTheme === 'dark');
    assert.deepEqual(await palette(), { value: 'dark', scheme: 'dark', background: 'rgb(15, 23, 42)' });
    if (process.env.DM_BOARD_THEME_DARK) await page.screenshot({ path: process.env.DM_BOARD_THEME_DARK, animations: 'disabled' });

    await theme.focus();
    await theme.press('ArrowDown');
    assert.equal(await theme.inputValue(), 'light');
    assert.equal((await palette()).value, 'light');
    await page.reload();
    assert.equal(await theme.inputValue(), 'light');
    await page.emulateMedia({ colorScheme: 'light' });
    await theme.selectOption('dark');
    await page.reload();
    assert.equal((await palette()).value, 'dark');
    await theme.selectOption('system');
    assert.equal((await palette()).value, 'light');

    const first = page.locator('.card button').first();
    const duration = () => first.evaluate(el => getComputedStyle(el).transitionDuration);
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    assert.equal(await duration(), '0.12s, 0.12s');
    await page.emulateMedia({ reducedMotion: 'reduce' });
    assert.equal(await duration(), '0s');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    assert.deepEqual(await tasks(), seeded);
    assert.deepEqual(mutations, []);
    assert.deepEqual(errors, []);

    const denied = await browser.newContext({ colorScheme: 'dark' });
    await denied.addInitScript(() => {
      Object.defineProperty(window, 'localStorage', { get() { throw new Error('not available'); } });
    });
    const restricted = await denied.newPage();
    await restricted.goto(url.href);
    const fallback = restricted.getByLabel('Тема', { exact: true });
    await fallback.selectOption('light');
    assert.equal(await restricted.locator('html').getAttribute('data-board-theme'), 'light');
    await restricted.reload();
    assert.equal(await restricted.locator('html').getAttribute('data-board-theme'), 'dark');
    await denied.close();
    await context.close();
    console.log('Kanban themes: OS change, keyboard, reload, no storage, reduced motion and unchanged board');
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
