// A successful edit and a failed refresh are different outcomes.
const assert = require('node:assert/strict');
const {readFile} = require('node:fs/promises');
const path = require('node:path');
const {chromium} = require('playwright');
const {withBoard} = require('./kanban-test-board.cjs');

async function verify(origin, cwd) {
  const browser = await chromium.launch({
    headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined,
  });
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const errors = [], writes = [];
    page.on('pageerror', error => errors.push(error.message));
    const api = endpoint => new URL(endpoint, origin).href;
    const tasks = async () => {
      const response = await page.request.get(api('/api/tasks'));
      assert.equal(response.status(), 200);
      return response.json();
    };
    assert.deepEqual(await tasks(), []);
    for (const label of ['Макет', 'Документация']) {
      assert.equal((await page.request.post(api('/api/add/' + encodeURIComponent(label)))).status(), 200);
    }
    const initial = await tasks();
    const edited = initial.find(task => task.title === 'Макет');
    assert.ok(edited);
    const escaped = encodeURIComponent(edited.id);
    const board = path.join(cwd, '.dm', 'board.json');
    const before = await readFile(board);
    await page.goto(origin.href);
    const search = page.getByRole('searchbox');
    await search.fill('макет');
    await page.evaluate(() => { window.boardTestNavigation = 'same-page'; });
    const card = page.locator(`.card[data-id="${edited.id}"]`);
    await card.locator('.edit-card').press('Enter');
    const dialog = page.locator('#edit-dialog');
    await dialog.waitFor();
    await page.locator('#edit-card-title').fill('Макет сохранён');
    await page.locator('#edit-card-description').fill('Точное описание');
    page.on('request', request => {
      if (request.method() === 'POST') writes.push(new URL(request.url()).pathname);
    });
    let refused = 0;
    await page.route(api('/api/tasks'), async route => {
      if (refused++ < 2) {
        await route.fulfill({status: 503, body: 'Test refresh failure'});
      } else {
        await route.continue();
      }
    });
    const outcome = page.waitForResponse(response => response.url() === api('/api/edit/' + escaped)
      && response.request().method() === 'POST');
    await page.locator('#edit-submit').click();
    assert.equal((await outcome).status(), 200);
    await dialog.waitFor({state: 'hidden'});
    await page.getByText('Изменение сохранено, но доска не обновилась.', {
      exact: true,
    }).waitFor();
    await page.waitForFunction(() => document.activeElement?.classList.contains('edit-card'));
    assert.equal(refused, 1);
    assert.deepEqual(writes, ['/api/edit/' + escaped]);
    assert.equal(await card.getByText('Макет', {exact: true}).count(), 1);
    const expected = initial.map(task => task.id === edited.id
      ? {...task, title: 'Макет сохранён', description: 'Точное описание'} : task);
    assert.deepEqual(await tasks(), expected);
    const saved = await readFile(board);
    assert.notDeepEqual(saved, before);

    const retry = page.getByRole('button', {name: 'Обновить доску'});
    await retry.waitFor();
    await retry.press('Enter');
    await page.waitForFunction(() => document.getElementById('board-refresh').getAttribute('aria-busy') === null
      && document.getElementById('message').textContent === 'Изменение сохранено, но доска не обновилась.');
    assert.equal(refused, 2, 'first manual refresh should fail without duplicating the write');
    assert.equal(await retry.evaluate(button => button === document.activeElement), true);
    assert.deepEqual(await readFile(board), saved);
    if (process.env.DM_BOARD_REFRESH_SCREENSHOT) await page.screenshot({path: process.env.DM_BOARD_REFRESH_SCREENSHOT});
    await retry.press('Enter');
    await card.getByText('Макет сохранён', {exact: true}).waitFor();
    await retry.waitFor({state: 'hidden'});
    await page.getByText('Доска обновлена.', {exact: true}).waitFor();
    assert.equal(refused, 3, 'two user retries must each make exactly one GET');
    assert.equal(await search.inputValue(), 'макет');
    assert.equal(await search.evaluate(input => input === document.activeElement), true);
    assert.equal(await page.evaluate(() => window.boardTestNavigation), 'same-page');
    assert.deepEqual(await tasks(), expected);
    assert.deepEqual(await readFile(board), saved);
    assert.deepEqual(writes, ['/api/edit/' + escaped], 'retry must not replay the edit');
    await page.unroute(api('/api/tasks'));
    let createReads = 0;
    await page.route(api('/api/tasks'), async route => {
      if (createReads++ === 0) await route.fulfill({status: 503, body: 'Test refresh failure after add'});
      else await route.continue();
    });
    await page.locator('#nt').fill('Макет второй');
    await page.locator('#board-add-submit').click();
    await retry.waitFor();
    const added = (await tasks()).filter(task => task.title === 'Макет второй');
    assert.equal(added.length, 1);
    const afterAdd = await readFile(board);
    await retry.press('Enter');
    await page.getByText('Макет второй', {exact: true}).waitFor();
    await retry.waitFor({state: 'hidden'});
    assert.equal(createReads, 2);
    assert.deepEqual(await tasks(), [...expected, added[0]]);
    assert.deepEqual(await readFile(board), afterAdd);
    assert.deepEqual(writes, ['/api/edit/' + escaped, '/api/add/' + encodeURIComponent('Макет второй')]);
    assert.equal(await search.inputValue(), 'макет');
    assert.deepEqual(errors, []);
    console.log('PASS: committed edit and add refreshed without new writes, navigation or filter resets');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
