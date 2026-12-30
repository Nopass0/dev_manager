const assert = require('node:assert/strict');
const path = require('node:path');
const {readFile} = require('node:fs/promises');
const {chromium} = require('playwright');
const {withBoard} = require('./kanban-test-board.cjs');

async function verify(url, cwd) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport: {width:390,height:844}, hasTouch: true, isMobile: true});
    for (const title of ['Find first', 'Other', 'Find last']) {
      assert.equal((await page.request.post(new URL('/api/add/' + encodeURIComponent(title), url).href)).status(), 200);
    }
    assert.equal((await page.request.post(new URL('/api/move/t3/done', url).href)).status(), 200);
    const board = path.join(cwd, '.dm', 'board.json');
    const previous = await readFile(board);
    const parseBoard = bytes => {
      const text = bytes.toString('utf8');
      const pivot = text.indexOf('\n');
      const json = text.slice(pivot + 1);
      assert.match(text.slice(0, pivot), /^[0-9a-f]{32}$/);
      return JSON.parse(json);
    };
    const seed = parseBoard(previous);
    const writes = [], errors = [];
    page.on('request', request => { if (request.method() === 'POST') writes.push(request.url()); });
    page.on('pageerror', error => errors.push(error.message));

    await page.goto(url.href);
    const last = page.getByRole('button', {name:'К последней найденной карточке'});
    const first = page.getByRole('button', {name:'К первой найденной карточке'});
    const search = page.getByRole('searchbox');
    const edit = page.locator('[data-id="t3"] .edit-card');
    await edit.waitFor();
    assert.equal(await last.isVisible(), false);
    await search.fill('Other');
    assert.equal(await last.isVisible(), false);
    assert.equal(await first.isEnabled(), true);
    await search.fill('None');
    assert.equal(await last.isVisible(), false);
    assert.equal(await first.isDisabled(), true);
    await search.fill('Find');
    assert.equal(await last.isEnabled(), true);
    const bounds = await last.boundingBox();
    assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= 390 && bounds.height >= 44, bounds);
    if (process.env.DM_BOARD_LAST_RESULT_SCREENSHOT) {
      await page.screenshot({path:process.env.DM_BOARD_LAST_RESULT_SCREENSHOT});
    }
    await last.tap();
    assert.equal(await edit.evaluate(node => node === document.activeElement), true);
    assert.equal(await search.inputValue(), 'Find');
    assert.equal(await page.locator('dialog[open]').count(), 0);
    await edit.press('Escape');
    assert.equal(await search.evaluate(node => node === document.activeElement), true);
    assert.deepEqual(await readFile(board), previous);
    assert.deepEqual(writes, []);
    const t3 = page.locator('[data-id="t3"]');
    const t1Edit = page.locator('[data-id="t1"] .edit-card');
    const editor = page.locator('#edit-dialog');
    const update = async (title) => {
      await edit.tap();
      await editor.waitFor();
      await page.locator('#edit-card-title').fill(title);
      const reply = page.waitForResponse(response =>
        new URL(response.url()).pathname === '/api/edit/t3' && response.request().method() === 'POST');
      await page.locator('#edit-submit').tap();
      assert.equal((await reply).status(), 200);
      await editor.waitFor({state: 'hidden'});
      assert.equal(await search.inputValue(), 'Find');
      assert.deepEqual(parseBoard(await readFile(board)), {
        ...seed, tasks: seed.tasks.map(task => task.id === 't3' ? {...task, title} : task),
      });
    };

    const oldAction = await edit.elementHandle();
    assert.ok(oldAction);
    await update('Find renamed last');
    await t3.getByText('Find renamed last', {exact: true}).waitFor();
    assert.equal(await oldAction.evaluate(node => node.isConnected), false);
    await last.tap();
    assert.equal(await edit.evaluate(node => node === document.activeElement), true);
    assert.equal(await page.locator('dialog[open]').count(), 0);
    await oldAction.dispose();

    await update('Renamed outside results');
    await t3.waitFor({state: 'hidden'});
    await page.waitForFunction(() => document.activeElement?.id === 'board-search');
    assert.equal(await last.isVisible(), false);
    assert.equal(await first.isEnabled(), true);
    await first.tap();
    assert.equal(await t1Edit.evaluate(node => node === document.activeElement), true);
    assert.equal(await page.locator('dialog[open]').count(), 0);
    await t1Edit.tap();
    await editor.waitFor();
    await page.locator('#edit-card-title').fill('Closed first');
    const removedLast = page.waitForResponse(response =>
      new URL(response.url()).pathname === '/api/edit/t1' && response.request().method() === 'POST');
    await page.locator('#edit-submit').tap();
    assert.equal((await removedLast).status(), 200);
    await editor.waitFor({state:'hidden'});
    await page.locator('[data-id="t1"]').waitFor({state:'hidden'});
    await page.waitForFunction(() => document.activeElement?.id === 'board-search');
    assert.equal(await search.inputValue(), 'Find');
    assert.equal(await first.isDisabled(), true);
    assert.equal(await last.isVisible(), false);
    await search.press('Enter');
    assert.equal(await search.evaluate(node => node === document.activeElement), true);
    assert.equal(await page.locator('dialog[open]').count(), 0);
    await search.fill('Closed first');
    assert.equal(await first.isEnabled(), true);
    assert.equal(await last.isVisible(), false);
    await first.tap();
    assert.equal(await t1Edit.evaluate(node => node === document.activeElement), true);
    assert.equal(await page.locator('dialog[open]').count(), 0);
    assert.deepEqual(parseBoard(await readFile(board)), {
      ...seed, tasks: seed.tasks.map(task =>
        task.id === 't1' ? {...task, title:'Closed first'} :
          task.id === 't3' ? {...task, title:'Renamed outside results'} : task),
    });
    assert.deepEqual(writes.map(url => new URL(url).pathname), ['/api/edit/t3', '/api/edit/t3', '/api/edit/t1']);
    assert.deepEqual(errors, []);
    console.log('PASS: mobile result actions track renames, empty matches, and search recovery without extra writes');
  } finally {
    await browser.close();
  }
}
withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
