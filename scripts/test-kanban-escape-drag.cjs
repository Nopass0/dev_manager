const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const { join } = require('node:path');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(origin, cwd) {
  const browser = await chromium.launch({
    headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined,
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1200, height: 790 }, reducedMotion: 'reduce' });
    for (const title of ['Alpha', 'Beta']) {
      assert.equal((await page.request.post(new URL('/api/add/' + title, origin).href)).status(), 200);
    }
    assert.equal((await page.request.post(new URL('/api/move/t2/doing', origin).href)).status(), 200);
    const store = join(cwd, '.dm', 'board.json');
    const before = await readFile(store);
    const errors = [], writes = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => {
      if (request.method() === 'POST') writes.push(new URL(request.url()).pathname);
    });
    await page.goto(origin.href);
    const source = page.locator('#todo [data-id=t1]');
    const target = page.locator('#doing [data-id=t2]');
    await source.waitFor();
    await target.waitFor();
    const a = await source.boundingBox(), b = await target.boundingBox();
    assert.ok(a && b);
    await page.mouse.move(a.x + 16, a.y + 10);
    await page.mouse.down();
    try {
      await page.mouse.move(a.x + 16, a.y + 34, { steps: 4 });
      await page.waitForSelector('#todo [data-id=t1].dragging', { timeout: 5000 });
      await page.mouse.move(b.x + 80, b.y + 3);
      await page.mouse.move(b.x + 81, b.y + 3);
      await page.waitForSelector('#doing .drop-before', { timeout: 5000 });
      await page.keyboard.press('Escape');
      await page.waitForSelector('.card.dragging, .drop-before', { state: 'hidden', timeout: 5000 });
    } finally {
      await page.mouse.up();
    }
    assert.equal(await source.isVisible(), true);
    assert.equal(await target.isVisible(), true);
    assert.deepEqual(await readFile(store), before, 'cancel must preserve the exact board bytes');
    assert.deepEqual(writes, [], 'Escape and mouse release must not send any POST');
    const done = page.waitForResponse(response => response.request().method() === 'POST'
      && new URL(response.url()).pathname === '/api/move/t1/doing/t2');
    await source.dragTo(target, { sourcePosition: { x: 16, y: 10 }, targetPosition: { x: 80, y: 3 } });
    assert.equal((await done).status(), 200);
    await page.reload();
    await page.locator('#doing [data-id=t1]').waitFor();
    assert.deepEqual(await page.locator('#doing .title').allTextContents(), ['Alpha', 'Beta']);
    assert.deepEqual(writes, ['/api/move/t1/doing/t2']);
    assert.deepEqual(errors, []);
    console.log('PASS: native Escape cancels mouse drag without a write; next move persists exact position once');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
