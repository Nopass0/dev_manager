// Exercise real browser focus while the disposable local board commits a move.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(origin) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 1000, height: 760}});
    const api = suffix => new URL(suffix, origin).href;
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    for (const label of ['Первая', 'Вторая']) {
      const response = await page.request.post(api('/api/add/' + encodeURIComponent(label)));
      assert.equal(response.status(), 200);
    }
    await page.goto(origin.href);
    const first = page.locator('[data-id=t1]');
    const second = page.locator('[data-id=t2]');
    await first.waitFor();
    await second.waitFor();
    const posts = [];
    page.on('request', request => {
      if (request.method() === 'POST') posts.push(new URL(request.url()).pathname);
    });

    const movePath = '/api/move/t1/doing';
    let intercepted;
    const requestStarted = new Promise(resolve => { intercepted = resolve; });
    let release;
    const gate = new Promise(resolve => { release = resolve; });
    await page.route(api(movePath), async route => {
      intercepted();
      await gate;
      await route.continue();
    });
    try {
      await first.getByRole('button', {name: 'Переместить в Doing'}).press('Enter');
      await requestStarted;
      // A real click on another card followed by actual keyboard navigation.
      await second.locator('.title').click();
      const edit = second.getByRole('button', {name: 'Редактировать карточку'});
      for (let step = 0; step < 8; step++) {
        if (await edit.evaluate(el => el === document.activeElement)) break;
        await page.keyboard.press('Tab');
      }
      assert.equal(await edit.evaluate(el => el === document.activeElement), true, 'focus before the save completes');
      release();
      await page.locator('#doing [data-id=t1]').waitFor();
      assert.equal(await edit.evaluate(el => el === document.activeElement), true,
        'the same edit button on the other card must retain focus after redraw');
      assert.deepEqual(posts, [movePath]);
      const response = await page.request.get(api('/api/tasks'));
      assert.equal(response.status(), 200);
      assert.deepEqual((await response.json()).map(t => [t.id, t.title, t.status]).sort(), [
        ['t1', 'Первая', 'doing'], ['t2', 'Вторая', 'todo'],
      ]);
      if (process.env.DM_BOARD_LATE_FOCUS_SCREENSHOT) {
        await page.screenshot({path: process.env.DM_BOARD_LATE_FOCUS_SCREENSHOT});
      }
      await page.reload();
      await page.locator('#doing [data-id=t1]').waitFor();
      await page.locator('#todo [data-id=t2]').waitFor();
      assert.deepEqual(posts, [movePath], 'focus preservation and reload must not replay a write');
      assert.deepEqual(errors, []);
    } finally {
      release();
    }
    console.log('PASS: one saved move preserves focus on a different card action');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
