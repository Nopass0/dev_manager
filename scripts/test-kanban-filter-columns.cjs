const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(url, cwd) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    for (const title of ['Match todo one', 'Match todo two', 'Other doing',
                         'Other done', 'Match done one', 'Match done two']) {
      assert.equal((await page.request.post(new URL('/api/add/' + encodeURIComponent(title), url).href)).status(), 200);
    }
    for (const [card, status] of [['t3', 'doing'], ['t4', 'done'], ['t5', 'done'], ['t6', 'done']]) {
      assert.equal((await page.request.post(new URL('/api/move/' + card + '/' + status, url).href)).status(), 200);
    }
    const board = path.join(cwd, '.dm', 'board.json');
    const before = await readFile(board);
    const writes = [], errors = [];
    page.on('request', request => { if (request.method() === 'POST') writes.push(request.url()); });
    page.on('pageerror', error => errors.push(error.message));

    await page.goto(url.href);
    const edit = id => page.locator('[data-id="' + id + '"] .edit-card');
    const focus = el => el.evaluate(node => node === document.activeElement);
    const search = page.getByRole('searchbox');
    await edit('t2').waitFor();
    await edit('t2').press('PageDown');
    assert.equal(await focus(edit('t2')), true, 'unfiltered keys are left alone');
    await search.fill('Match');
    await search.press('Enter');
    await edit('t1').press('ArrowDown');
    assert.equal(await focus(edit('t2')), true);
    await edit('t2').press('Shift+PageDown');
    assert.equal(await focus(edit('t2')), true);
    await edit('t2').press('PageDown');
    assert.equal(await focus(edit('t5')), true, 'PageDown skips the filtered-out middle and first Done card');
    await edit('t5').press('PageDown');
    assert.equal(await focus(edit('t5')), true, 'the last matching column does not wrap');
    if (process.env.DM_BOARD_FILTER_COLUMNS_SCREENSHOT) {
      await page.screenshot({path: process.env.DM_BOARD_FILTER_COLUMNS_SCREENSHOT});
    }
    await edit('t5').press('ArrowDown');
    await edit('t6').press('PageUp');
    assert.equal(await focus(edit('t1')), true, 'PageUp chooses the first previous column match');
    await edit('t1').press('PageUp');
    assert.equal(await focus(edit('t1')), true, 'the first matching column does not wrap');
    await edit('t1').press('Escape');
    assert.equal(await focus(search), true);
    assert.equal(await search.inputValue(), 'Match');
    assert.equal(await page.locator('dialog[open]').count(), 0);
    assert.deepEqual(await readFile(board), before);
    assert.deepEqual(writes, []);
    assert.deepEqual(errors, []);
    console.log('PASS: Page Up/Down traverse matching columns only, preserving filters and board bytes');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
