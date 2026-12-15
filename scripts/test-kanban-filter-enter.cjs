const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(url, cwd) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    for (const name of ['First match', 'Hidden', 'Second match']) {
      assert.equal((await page.request.post(new URL('/api/add/' + name, url).href)).status(), 200);
    }
    const readBoard = () => readFile(path.join(cwd, '.dm', 'board.json'));
    const before = await readBoard();
    const writes = [], errors = [];
    page.on('request', request => { if (request.method() === 'POST') writes.push(request.url()); });
    page.on('pageerror', error => errors.push(error.message));

    await page.goto(url.href);
    const result = page.locator('.card:visible .edit-card').first();
    await result.waitFor();
    const search = page.getByRole('searchbox');
    const priority = page.getByLabel('Приоритет', {exact: true});
    const jump = page.locator('#board-jump-results');
    const hasFocus = el => el.evaluate(node => node === document.activeElement);

    await search.press('Enter');
    assert.equal(await hasFocus(search), true);
    assert.equal(await jump.isVisible(), false);

    await priority.selectOption('0');
    assert.equal(await search.inputValue(), '');
    assert.equal(await jump.isEnabled(), true);
    const last = page.locator('.card:not([hidden]) .edit-card').last();
    await search.press('Shift+Enter');
    assert.equal(await hasFocus(last), true, 'Shift+Enter must focus the last visible result');
    await last.press('Escape');
    assert.equal(await hasFocus(search), true);
    await search.press('Enter');
    assert.equal(await hasFocus(result), true);
    assert.equal(await page.locator('dialog[open]').count(), 0);
    assert.equal(await priority.inputValue(), '0');
    await result.press('Shift+Escape');
    assert.equal(await hasFocus(result), true);
    await result.press('Escape');
    assert.equal(await hasFocus(search), true);
    assert.equal(await priority.inputValue(), '0');
    assert.equal(await jump.isEnabled(), true);
    assert.equal(await page.locator('dialog[open]').count(), 0);
    if (process.env.DM_BOARD_FILTER_ENTER_SCREENSHOT) {
      await page.screenshot({path: process.env.DM_BOARD_FILTER_ENTER_SCREENSHOT});
    }
    await priority.selectOption('');
    // Set up the title filter independently of text-entry support in headless
    // browsers. Enter, Escape and the arrows below are actual key events.
    const setQuery = value => search.evaluate((input, query) => {
      input.value = query;
      input.dispatchEvent(new Event('input', {bubbles: true}));
    }, value);
    await setQuery('match');
    await search.press('Enter');
    const visible = page.locator('.card:not([hidden]) .edit-card');
    assert.equal(await visible.count(), 2);
    assert.equal(await page.locator('.card', {hasText: 'Hidden'}).isVisible(), false);
    const first = visible.nth(0), second = visible.nth(1);
    assert.equal(await hasFocus(first), true);
    await first.press('Escape');
    await search.press('Shift+Enter');
    assert.equal(await hasFocus(second), true);
    await second.press('Escape');
    await search.press('Enter');
    await first.press('ArrowUp');
    assert.equal(await hasFocus(first), true);
    await first.press('Shift+ArrowDown');
    assert.equal(await hasFocus(first), true);
    await first.press('ArrowDown');
    assert.equal(await hasFocus(second), true, 'ArrowDown must focus the next visible result');
    await second.press('ArrowDown');
    assert.equal(await hasFocus(second), true);
    await second.press('ArrowUp');
    assert.equal(await hasFocus(first), true);
    await first.press('Shift+End');
    assert.equal(await hasFocus(first), true);
    await first.press('End');
    assert.equal(await hasFocus(second), true, 'End must focus the last visible result');
    await second.press('End');
    assert.equal(await hasFocus(second), true);
    await second.press('Home');
    assert.equal(await hasFocus(first), true, 'Home must focus the first visible result');
    await first.press('Home');
    assert.equal(await hasFocus(first), true);
    await first.press('Escape');
    assert.equal(await hasFocus(search), true);
    assert.equal(await search.inputValue(), 'match');
    assert.equal(await page.locator('dialog[open]').count(), 0);
    if (process.env.DM_BOARD_FILTER_NAV_SCREENSHOT) {
      await search.press('Enter');
      await first.press('End');
      await page.screenshot({path: process.env.DM_BOARD_FILTER_NAV_SCREENSHOT});
    }
    const articles = page.locator('.card:not([hidden])');
    const firstCard = articles.nth(0), secondCard = articles.nth(1);
    await firstCard.focus();
    await firstCard.press('ArrowDown');
    assert.equal(await hasFocus(secondCard), true, 'card navigation must keep focus on the card');
    await secondCard.press('Home');
    assert.equal(await hasFocus(firstCard), true);
    await firstCard.press('Shift+ArrowDown');
    assert.equal(await hasFocus(firstCard), true);
    await firstCard.press('End');
    assert.equal(await hasFocus(secondCard), true);
    await secondCard.press('Escape');
    assert.equal(await hasFocus(search), true);
    assert.equal(await search.inputValue(), 'match');
    assert.equal(await page.locator('dialog[open]').count(), 0);
    await setQuery('no-such-result');
    await search.press('Shift+Enter');
    assert.equal(await hasFocus(search), true);
    assert.equal(await jump.isEnabled(), false);
    await setQuery('');
    await result.focus();
    await result.press('End');
    assert.equal(await hasFocus(result), true);
    await result.press('Escape');
    assert.equal(await hasFocus(result), true);
    assert.deepEqual(await readBoard(), before);
    assert.deepEqual(writes, []);
    assert.deepEqual(errors, []);
    console.log('PASS: Enter and Shift+Enter focus the first and last filtered result, arrows and Home/End skip hidden cards and Escape preserves filters; no writes or reorder');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
