const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const { execFileSync } = require('node:child_process');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(origin) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH});
  try {
    const context = await browser.newContext({viewport: {width: 1100, height: 850}, reducedMotion: 'reduce'});
    const first = await context.newPage();
    const second = await context.newPage();
    const api = (page, method, path) => page.request.fetch(new URL(path, origin).href, {method});
    const read = async () => (await api(second, 'GET', '/api/tasks')).json();
    assert.deepEqual(await read(), []);
    for (const title of ['Альфа', 'Бета']) {
      assert.equal((await api(second, 'POST', '/api/add/' + encodeURIComponent(title))).status(), 200);
    }
    if (process.env.DM_BOARD_SOURCE_BASE) {
      // Optional local pre-build mode: use the old executable for genuine HTTP
      // and storage, replacing only the exact inline source in its document.
      const file = 'crates/dm-cli/src/board/client.js';
      const old = execFileSync('git', ['show', process.env.DM_BOARD_SOURCE_BASE + ':' + file], {encoding: 'utf8'});
      const next = await readFile(file, 'utf8');
      assert.notEqual(old, next);
      await first.route(url => url.href === origin.href, async route => {
        const response = await route.fetch();
        assert.equal(response.status(), 200);
        const html = await response.text();
        assert.equal(html.split(old).length, 2, 'compiled board must contain exact previous script once');
        await route.fulfill({response, body: html.replace(old, () => next)});
      });
    }
    const writes = [];
    const errors = [];
    first.on('request', request => {
      if (request.method() === 'POST') writes.push(new URL(request.url()).pathname);
    });
    first.on('pageerror', error => errors.push(error.message));
    await first.goto(origin.href);
    const source = first.locator('[data-id=t1]');
    await source.getByRole('button', {name: 'Переместить в выбранную позицию'}).click();
    const dialog = first.getByRole('dialog', {name: 'Переместить карточку'});
    await dialog.getByLabel('Колонка').selectOption('doing');
    await second.goto(origin.href);
    const removing = second.waitForResponse(r => new URL(r.url()).pathname === '/api/delete/t1');
    await second.locator('[data-id=t1]').getByRole('button', {name: 'Удалить карточку'}).click();
    assert.equal((await removing).status(), 200);
    const remaining = await read();
    assert.deepEqual(remaining.map(card => card.id), ['t2']);

    const missing = first.waitForResponse(r => new URL(r.url()).pathname === '/api/move/t1/doing');
    await dialog.getByRole('button', {name: 'Переместить', exact: true}).click();
    assert.equal((await missing).status(), 404);
    await dialog.waitFor({state: 'hidden', timeout: 4000});
    await first.waitForFunction(() => document.activeElement?.id === 'nt', null, {timeout: 4000});
    await first.locator('#message').getByText('Карточка уже удалена. Доска обновлена.', {exact: true}).waitFor();
    assert.equal(await source.count(), 0);
    assert.equal(await first.locator('[data-id=t2]').count(), 1);
    assert.deepEqual(writes, ['/api/move/t1/doing']);
    assert.deepEqual(await read(), remaining);
    if (process.env.DM_BOARD_MISSING_MOVE_SCREENSHOT) {
      await first.screenshot({path: process.env.DM_BOARD_MISSING_MOVE_SCREENSHOT});
    }
    await first.reload();
    await first.locator('[data-id=t2]').waitFor();
    assert.equal(await source.count(), 0);
    assert.deepEqual(await read(), remaining);
    assert.deepEqual(writes, ['/api/move/t1/doing']);

    // A failed refresh is not evidence that we know the current board state.
    await first.locator('[data-id=t2]').getByRole('button', {name: 'Переместить в выбранную позицию'}).click();
    await dialog.getByLabel('Колонка').selectOption('done');
    assert.equal((await api(second, 'POST', '/api/delete/t2')).status(), 200);
    let reads = 0;
    await first.route('**/api/tasks', route => {
      reads++;
      return route.fulfill({status: 503, body: '{}'});
    });
    const againMissing = first.waitForResponse(r => new URL(r.url()).pathname === '/api/move/t2/done');
    await dialog.getByRole('button', {name: 'Переместить', exact: true}).click();
    assert.equal((await againMissing).status(), 404);
    await dialog.getByText('Карточку не удалось переместить и доска не обновилась. Перезагрузите страницу.', {exact: true}).waitFor();
    assert.equal(reads, 1);
    assert.deepEqual(writes, ['/api/move/t1/doing', '/api/move/t2/done']);
    assert.deepEqual(await read(), []);
    assert.deepEqual(errors, []);
    console.log('Kanban missing move source: refreshed, restored focus, no retry, storage unchanged');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
