const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(origin) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH});
  try {
    const context = await browser.newContext({viewport: {width: 1100, height: 850}, reducedMotion: 'reduce'});
    const first = await context.newPage();
    const second = await context.newPage();
    const post = (page, path) => page.request.post(new URL(path, origin).href);
    const read = async () => (await second.request.get(new URL('/api/tasks', origin).href)).json();
    assert.deepEqual(await read(), []);
    for (const value of ['Альфа', 'Бета', 'Гамма']) {
      assert.equal((await post(second, '/api/add/' + encodeURIComponent(value))).status(), 200);
    }
    assert.equal((await post(second, '/api/move/t2/doing')).status(), 200);
    assert.equal((await post(second, '/api/move/t3/doing')).status(), 200);
    await second.goto(origin.href);
    const posts = [], errors = [];
    first.on('request', request => {
      if (request.method() === 'POST') posts.push(new URL(request.url()).pathname);
    });
    first.on('pageerror', error => errors.push(error.message));
    await first.goto(origin.href);
    await first.locator('[data-id=t1]').getByRole('button', {name: 'Переместить в выбранную позицию'}).click();
    const dialog = first.getByRole('dialog', {name: 'Переместить карточку'});
    const column = dialog.getByLabel('Колонка');
    const position = dialog.getByLabel('Позиция');
    const submit = dialog.getByRole('button', {name: 'Переместить', exact: true});
    await column.selectOption('doing');
    await position.selectOption('t2');
    assert.equal((await post(second, '/api/move/t2/done')).status(), 200);
    const before = await read();
    const bad = first.waitForResponse(r => new URL(r.url()).pathname === '/api/move/t1/doing/t2');
    await submit.click();
    assert.equal((await bad).status(), 409);
    await dialog.getByText('Позиция уже изменилась. Доска обновлена. Выберите место заново.', {exact: true}).waitFor();
    assert.equal(await column.inputValue(), 'doing');
    assert.deepEqual(await position.locator('option').evaluateAll(nodes => nodes.map(node => node.value)), ['', 't3']);
    await first.waitForFunction(() => document.activeElement.id === 'move-before');
    assert.deepEqual(await read(), before);
    assert.deepEqual(posts, ['/api/move/t1/doing/t2'], 'do not retry the rejected write');
    if (process.env.DM_BOARD_CONFLICT_SCREENSHOT) {
      await first.screenshot({path: process.env.DM_BOARD_CONFLICT_SCREENSHOT});
    }
    await position.selectOption('t3');
    await submit.click();
    await dialog.waitFor({state: 'hidden'});
    await first.reload();
    await first.waitForFunction(() => document.querySelectorAll('#doing .card').length === 2);
    assert.deepEqual(await first.locator('#doing .title').allTextContents(), ['Альфа', 'Гамма']);
    assert.deepEqual(await first.locator('#done .title').allTextContents(), ['Бета']);
    assert.deepEqual(posts, ['/api/move/t1/doing/t2', '/api/move/t1/doing/t3']);
    assert.deepEqual(errors, []);
    console.log('DEV0500_BOARD_STALE_ANCHOR_RECOVERY_PASS');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
