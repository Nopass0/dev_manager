const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(url) {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.DM_CHROMIUM_PATH || undefined,
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1000, height: 760 }, reducedMotion: 'reduce' });
    page.setDefaultTimeout(6000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    for (const name of ['Alpha - extra', 'Beta - move me']) {
      assert.equal((await page.request.post(new URL('/api/add/' + encodeURIComponent(name), url).href)).status(), 200);
    }
    await page.goto(url.href);
    const moved = page.locator('[data-id=t2]');
    const search = page.locator('#board-search');
    await moved.waitFor();
    let release;
    const gate = new Promise(resolve => { release = resolve; });
    let received;
    const held = new Promise(resolve => { received = resolve; });
    let loads = 0;
    const match = new URL('/api/tasks', url).href;
    await page.route(match, async route => {
      loads++;
      const upstream = await route.fetch();
      received(upstream.status());
      await gate;
      await route.fulfill({ response: upstream });
    });
    const posts = [];
    page.on('request', req => {
      if (req.method() === 'POST' && new URL(req.url()).pathname.startsWith('/api/move/')) posts.push(req.url());
    });
    const initialNode = await moved.elementHandle();
    try {
      const saved = page.waitForResponse(res =>
        res.request().method() === 'POST' && new URL(res.url()).pathname === '/api/move/t2/doing');
      await moved.getByRole('button', { name: 'Переместить в Doing' }).click();
      assert.equal((await saved).status(), 200);
      const observed = await Promise.race([held, page.waitForTimeout(5000).then(() => {
        throw new Error('post-save board reload not observed');
      })]);
      assert.equal(observed, 200);
      await search.focus();
      await search.pressSequentially('Alpha');
      assert.equal(await moved.isVisible(), false);
      assert.equal(await search.evaluate(el => el === document.activeElement), true);
      release();
      await page.waitForFunction(old => !old.isConnected, initialNode);
      assert.equal(await search.evaluate(el => el === document.activeElement), true);
      assert.equal(await search.inputValue(), 'Alpha');
      assert.equal(await moved.isVisible(), false);
      await search.press('Escape');
      await page.locator('#doing [data-id=t2]').waitFor();
      assert.equal(await search.evaluate(el => el === document.activeElement), true);
      assert.equal(loads, 1);
      assert.equal(posts.length, 1);
    } finally {
      release();
      await page.unroute(match);
      await initialNode.dispose();
    }
    await page.reload();
    await page.locator('#doing [data-id=t2]').waitFor();
    assert.deepEqual(errors, []);
    console.log('PASS: delayed real board reload preserves typed search, active focus, exact single move and persisted position');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
