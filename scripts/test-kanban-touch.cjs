// Playwright must point at an empty, disposable "dm board" on loopback.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const { join } = require('node:path');
const { withBoard } = require('./kanban-test-board.cjs');

async function run(url, cwd) {
  assert.equal(url.protocol, 'http:');
  assert.equal(url.hostname, '127.0.0.1');
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH});
  try {
    const context = await browser.newContext({hasTouch: true, isMobile: true,
      viewport: {width: 390, height: 650}, deviceScaleFactor: 1});
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    const errors = [];
    const posts = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => {
      const path = new URL(request.url()).pathname;
      if (request.method() === 'POST' && path.startsWith('/api/move/')) posts.push(path);
    });
    assert.deepEqual(await (await page.request.get(new URL('/api/tasks', url).href)).json(), []);
    for (const name of ['Alpha', 'Beta', 'Gamma']) {
      assert.equal((await page.request.post(new URL('/api/add/' + name, url).href)).status(), 200);
    }
    assert.equal((await page.request.post(new URL('/api/move/t3/doing', url).href)).status(), 200);
    await page.goto(url.href);
    const card = id => page.locator('[data-id="' + id + '"]');
    const grip = id => card(id).locator('.drag-handle');
    const bounds = async locator => {
      await locator.waitFor();
      const box = await locator.boundingBox();
      assert.ok(box);
      return box;
    };
    const point = (x, y) => ({x: Math.round(x), y: Math.round(y), id: 1});
    const center = box => point(box.x + box.width / 2, box.y + box.height / 2);
    const act = (type, contacts) => cdp.send('Input.dispatchTouchEvent', {
      type, touchPoints: Array.isArray(contacts) ? contacts : contacts ? [contacts] : [],
    });
    async function order(status, expected) {
      await page.waitForFunction(([status, expected]) =>
        JSON.stringify([...document.querySelectorAll('#' + status + ' .title')].map(n => n.textContent))
          === JSON.stringify(expected), [status, expected], {timeout: 5000});
    }

    // A tap and a short motion never commit or display an insertion marker.
    // Playwright can report a bounding box for a handle below the viewport.
    // Position the handle using the browser before sending screen coordinates.
    await grip('t2').scrollIntoViewIfNeeded();
    let start = center(await bounds(grip('t2')));
    assert.equal(await page.evaluate(({x, y}) =>
      document.elementFromPoint(x, y)?.closest('.drag-handle')?.closest('.card')?.dataset.id,
    start), 't2');
    await act('touchStart', start);
    await act('touchMove', point(start.x + 3, start.y + 2));
    await act('touchEnd');
    assert.equal(await page.locator('.dragging,.drop-before,.drop-end').count(), 0);
    assert.deepEqual(posts, []);

    let target = await bounds(card('t1'));
    const before = point(target.x + 70, target.y + 4);
    assert.equal(await page.evaluate(({x, y}) => document.elementFromPoint(x, y)?.closest('.card')?.dataset.id,
      before), 't1');
    await act('touchStart', start);
    await act('touchMove', before);
    await page.locator('[data-id="t1"].drop-before').waitFor();
    await act('touchCancel');
    assert.equal(await page.locator('.dragging,.drop-before,.drop-end').count(), 0);
    assert.deepEqual(posts, []);

    // Hybrid devices can cancel a live touch drag with a physical keyboard.
    // Releasing the still-held touch afterwards must not persist an old anchor.
    const escapeFile = cwd && join(cwd, '.dm', 'board.json');
    const beforeEscape = escapeFile && await readFile(escapeFile);
    await act('touchStart', start);
    await act('touchMove', before);
    await page.locator('[data-id="t1"].drop-before').waitFor();
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('.dragging,.drop-before,.drop-end').count(), 0,
      'Escape must cancel the touch drag before its contact is released');
    await act('touchEnd');
    assert.deepEqual(posts, []);
    await order('todo', ['Alpha', 'Beta']);
    if (escapeFile) assert.deepEqual(await readFile(escapeFile), beforeEscape);

    // Leaving the columns clears the marker; release must not commit the
    // last valid anchor. Use actual viewport hit-testing of an empty gutter.
    const outside = await page.evaluate(() => {
      for (const y of [8, Math.floor(innerHeight / 2), innerHeight - 8]) {
        for (const x of [2, innerWidth - 2]) {
          const hit = document.elementFromPoint(x, y);
          if (hit && !hit.closest('.column')) return {x, y, id: 1};
        }
      }
      return null;
    });
    assert.ok(outside, 'expected a real hit outside the board columns');
    const boardFile = cwd && join(cwd, '.dm', 'board.json');
    const beforeOutsideDrop = boardFile && await readFile(boardFile);
    await act('touchStart', start);
    await act('touchMove', before);
    await page.locator('[data-id="t1"].drop-before').waitFor();
    await act('touchMove', outside);
    await page.locator('.drop-before,.drop-end').first().waitFor({state: 'hidden'});
    await page.locator('.card.dragging').waitFor();
    await act('touchEnd');
    await page.locator('.card.dragging').waitFor({state: 'hidden'});
    assert.deepEqual(posts, []);
    await order('todo', ['Alpha', 'Beta']);
    if (boardFile) assert.deepEqual(await readFile(boardFile), beforeOutsideDrop);

    // A second physical contact cancels an already visible insertion.
    // Release both contacts, then prove the cancelled gesture was not queued.
    await act('touchStart', start);
    await act('touchMove', before);
    await page.locator('[data-id="t1"].drop-before').waitFor();
    const beforeCancel = boardFile && await readFile(boardFile);
    const second = {x: before.x + 28, y: before.y + 24, id: 2};
    await act('touchStart', [before, second]);
    await page.locator('.dragging,.drop-before,.drop-end').first().waitFor({state: 'hidden'});
    await act('touchEnd');
    assert.deepEqual(posts, []);
    await order('todo', ['Alpha', 'Beta']);
    if (boardFile) assert.deepEqual(await readFile(boardFile), beforeCancel);

    await act('touchStart', start);
    await act('touchMove', before);
    await page.locator('[data-id="t1"].drop-before').waitFor();
    const saved = page.waitForResponse(r => new URL(r.url()).pathname === '/api/move/t2/todo/t1');
    await act('touchEnd');
    assert.equal((await saved).status(), 200);
    await order('todo', ['Beta', 'Alpha']);

    // Drag across columns; commit exactly the marker that was shown.
    // Scroll before the gesture to frame both real touch targets, rather
    // than depending on the height of controls above the board.
    target = await bounds(card('t3'));
    await page.evaluate(y => window.scrollBy({top: Math.max(0, y - innerHeight + 90),
      behavior: 'instant'}), target.y);
    start = center(await bounds(grip('t1')));
    target = await bounds(card('t3'));
    const across = point(target.x + 50, target.y + 4);
    assert.ok(start.y > 0 && start.y < 650 && across.y > 0 && across.y < 650);
    const moved = page.waitForResponse(r => new URL(r.url()).pathname === '/api/move/t1/doing/t3');
    await act('touchStart', start);
    await act('touchMove', across);
    await page.locator('[data-id="t3"].drop-before').waitFor();
    await act('touchEnd');
    assert.equal((await moved).status(), 200);
    await order('doing', ['Alpha', 'Gamma']);
    await page.reload();
    await order('doing', ['Alpha', 'Gamma']);

    if (process.env.DM_BOARD_TOUCH_SCREENSHOT) {
      await page.screenshot({path: process.env.DM_BOARD_TOUCH_SCREENSHOT});
    }

    // A swipe on the card body is native scrolling, never a drag request.
    for (let i = 0; i < 9; ++i) {
      assert.equal((await page.request.post(new URL('/api/add/Scroll-' + i, url).href)).status(), 200);
    }
    await page.reload();
    await card('t2').waitFor();
    const title = await bounds(card('t2').locator('.title'));
    const onTitle = point(title.x + 32, title.y + title.height / 2);
    await act('touchStart', onTitle);
    for (let i = 1; i < 7; ++i) await act('touchMove', point(onTitle.x, onTitle.y - i * 20));
    await act('touchEnd');
    await page.waitForFunction(() => scrollY > 30, undefined, {timeout: 5000});
    assert.deepEqual(posts, ['/api/move/t2/todo/t1', '/api/move/t1/doing/t3']);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    assert.deepEqual(errors, []);
    console.log('PASS: mobile taps, touch, Escape and two-contact cancellation, outside drop, exact intra/cross-column anchors, reload, native scrolling');
  } finally {
    await browser.close();
  }
}

const proof = process.env.DM_BINARY
  ? withBoard(process.env.DM_BINARY, run)
  : run(new URL(process.env.DM_BOARD_TEST_URL || 'http://127.0.0.1:19117/'));
proof.catch(error => {
  console.error(error);
  process.exitCode = 1;
});
