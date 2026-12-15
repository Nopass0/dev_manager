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
    assert.deepEqual(errors, []);
    console.log('PASS: native Kanban page taps the last filtered result without writing or opening a dialog');
  } finally {
    await browser.close();
  }
}
withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
