const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(url, cwd) {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    for (const title of ['日本の予定', 'Other']) {
      assert.equal((await page.request.post(new URL('/api/add/' + encodeURIComponent(title), url).href)).status(), 200);
    }
    const file = path.join(cwd, '.dm', 'board.json');
    const before = await readFile(file);
    const writes = [], errors = [];
    page.on('request', request => { if (request.method() === 'POST') writes.push(request.url()); });
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(url.href);
    await page.locator('.card').first().waitFor();
    const search = page.getByRole('searchbox');
    const results = page.locator('.card:not([hidden])');
    const edit = results.locator('.edit-card');
    const composingEvents = await search.evaluateHandle(el => {
      const events=[];
      el.addEventListener('keydown', e => events.push([e.key, e.isComposing]));
      return events;
    });
    const cdp = await page.context().newCDPSession(page);
    const focused = loc => loc.evaluate(node => document.activeElement === node);
    await search.focus();
    await cdp.send('Input.imeSetComposition', {text:'日本',selectionStart:2,selectionEnd:2});
    assert.equal(await search.inputValue(), '日本');
    assert.equal(await results.count(), 1);
    await search.press('Enter');
    assert.ok((await composingEvents.jsonValue()).some(([key, composing]) => key === 'Enter' && composing));
    assert.equal(await focused(search), true);
    assert.equal(await page.locator('dialog[open]').count(), 0);
    await cdp.send('Input.insertText', {text:'日本'});
    assert.equal(await search.inputValue(), '日本');
    await search.press('Enter');
    assert.equal(await focused(edit), true);
    await edit.press('Escape');
    assert.equal(await focused(search), true);
    assert.equal(await search.inputValue(), '日本');
    assert.deepEqual(await readFile(file), before);
    assert.deepEqual(writes, []);
    assert.deepEqual(errors, []);
    console.log('PASS: IME confirmation keeps search focus; the following ordinary Enter focuses its visible result');
  } finally {
    await browser.close();
  }
}
withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
