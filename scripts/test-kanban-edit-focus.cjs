const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(origin) {
  const browser = await chromium.launch({
    headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined,
  });
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}, reducedMotion: 'reduce'});
    const added = await page.request.post(new URL('/api/add/Example', origin).href);
    assert.equal(added.status(), 200);
    const requestPaths = [];
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', req => {
      if (req.method() === 'POST') requestPaths.push(new URL(req.url()).pathname);
    });
    await page.goto(origin.href);
    const card = page.locator('[data-id=t1]');
    const edit = card.getByRole('button', {name: 'Редактировать карточку'});
    const move = card.getByRole('button', {name: 'Переместить в Doing'});
    const dialog = page.locator('#edit-dialog');
    const path = '/api/move/t1/doing';
    let started, release;
    const arrived = new Promise(resolve => { started = resolve; });
    const pending = new Promise(resolve => { release = resolve; });
    await page.route(new URL(path, origin).href, async route => {
      started();
      await pending;
      await route.continue();
    });
    const focused = () => edit.evaluate(node => node === document.activeElement);
    try {
      await move.press('Enter');
      await Promise.race([arrived, page.waitForTimeout(5000).then(() => {
        throw new Error('Move request was not intercepted');
      })]);
      for (let step = 0; step < 8 && !await focused(); step++) await page.keyboard.press('Tab');
      assert.equal(await focused(), true, 'Edit is reached by Tab while the move is pending');
    } finally {
      release();
    }
    await page.locator('#doing [data-id=t1]').waitFor();
    assert.equal(await focused(), true, 'Edit on the same moved card keeps keyboard focus');
    await page.keyboard.press('Enter');
    await dialog.waitFor({state: 'visible'});
    await page.keyboard.press('Escape');
    await dialog.waitFor({state: 'hidden'});
    const state = await page.request.get(new URL('/api/tasks', origin).href);
    assert.equal(state.status(), 200);
    assert.deepEqual((await state.json()).map(task => [task.id, task.title, task.status]), [
      ['t1', 'Example', 'doing'],
    ]);
    assert.deepEqual(requestPaths, [path], 'opening/cancelling Edit must not replay a move');
    assert.deepEqual(errors, []);
    console.log('PASS: Tab and Enter reach Edit on the same moved card; one persisted move');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
