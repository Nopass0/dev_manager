const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const {withBoard} = require('./kanban-test-board.cjs');

async function verify(url) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 1000, height: 760}});
    const add = new URL('/api/add/First', url);
    assert.equal((await page.request.post(add.href)).status(), 200);
    const readBoard = async () => (await page.request.get(new URL('/api/tasks', url).href)).json();
    const before = await readBoard();
    const writes = [];
    const errors = [];
    page.on('request', request => { if (request.method() === 'POST') writes.push(request.url()); });
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(url.href);
    const card = page.locator('.card').first();
    await card.waitFor();
    const search = page.getByRole('searchbox');
    const refresh = page.locator('#board-refresh');
    const hasFocus = el => el.evaluate(node => document.activeElement === node);
    assert.equal(await search.getAttribute('aria-keyshortcuts'), 'Control+Shift+F Enter Shift+Enter');

    await search.fill('Fir');
    await refresh.focus();
    await page.keyboard.press('Control+Shift+F');
    assert.equal(await hasFocus(search), true);
    assert.equal(await search.inputValue(), 'Fir');
    await search.press('Escape');
    assert.equal(await search.inputValue(), '');

    const draft = page.locator('#nt');
    await draft.fill('unsaved draft');
    await page.keyboard.press('Control+Shift+F');
    assert.equal(await hasFocus(draft), true);
    assert.equal(await draft.inputValue(), 'unsaved draft');

    await card.getByRole('button', {name: 'Редактировать карточку'}).click();
    const desc = page.locator('#edit-card-description');
    await desc.fill('unsaved in modal');
    await page.keyboard.press('Control+Shift+F');
    assert.equal(await hasFocus(desc), true);
    assert.equal(await desc.inputValue(), 'unsaved in modal');
    await page.keyboard.press('Escape');
    await page.locator('#edit-dialog:not([open])').waitFor({state: 'attached'});
    await refresh.focus();
    await page.keyboard.press('Control+Shift+F');
    assert.equal(await hasFocus(search), true);
    assert.deepEqual(await readBoard(), before);
    assert.deepEqual(writes, []);
    assert.deepEqual(errors, []);
    console.log('Search shortcut focuses search, preserves draft/dialog, and never writes the board');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
