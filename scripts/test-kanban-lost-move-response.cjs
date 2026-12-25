// A local test board commits the move before Chromium loses its response.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(origin) {
  const browser = await chromium.launch({
    headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined,
  });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(2500);
    const at = route => new URL(route, origin).href;
    for (const name of ['Первая', 'Вторая']) {
      assert.equal((await page.request.post(at('/api/add/' + encodeURIComponent(name)))).status(), 200);
    }
    const path = '/api/move/t1/doing';
    const posts = [];
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => {
      if (request.method() === 'POST') posts.push(new URL(request.url()).pathname);
    });
    await page.route(at(path), async route => {
      assert.equal((await route.fetch()).status(), 200);
      await route.abort('connectionreset');
    });
    await page.goto(origin.href);
    const finder = page.getByLabel('Поиск по названию, описанию и меткам');
    await page.locator('#todo [data-id=t1]').getByRole('button', {name:'Переместить в Doing'}).click();
    await page.getByText(/Нет ответа сервера/).waitFor();
    assert.equal(await page.locator('#todo [data-id=t1]').count(), 1);
    assert.equal((await (await page.request.get(at('/api/tasks'))).json()).find(t => t.id === 't1').status, 'doing');
    const refresh = page.getByRole('button', {name:'Обновить доску'});
    await refresh.waitFor();
    await page.locator('#todo [data-id=t1]').getByRole('button', {name:'Переместить в Doing'}).click();
    assert.deepEqual(posts, [path], 'do not retry an unacknowledged write');
    await finder.fill('Первая');
    await page.route(at('/api/tasks'), route => route.fulfill({status:503}), {times:1});
    await refresh.click();
    await page.getByText(/Нет ответа сервера/).waitFor();
    assert.equal(await refresh.isVisible(), true);
    await refresh.click();
    await page.locator('#doing [data-id=t1]').waitFor();
    assert.equal(await finder.inputValue(), 'Первая');
    assert.equal(await page.locator('#todo [data-id=t2]').isHidden(), true);
    assert.deepEqual(posts, [path]);
    assert.deepEqual(errors, []);
    if (process.env.DM_BOARD_LOST_MOVE_SCREENSHOT) {
      await page.screenshot({path:process.env.DM_BOARD_LOST_MOVE_SCREENSHOT});
    }
    console.log('PASS: uncertain move reconciles with read-only refresh after a failed read; no replay');
  } finally { await browser.close(); }
}
withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
