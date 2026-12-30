const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.DM_CHROMIUM_PATH, headless: true });
  try {
    await withBoard(process.env.DM_BINARY, async url => {
      const page = await browser.newPage({ viewport: { width: 390, height: 844 }, reducedMotion: 'reduce' });
      const requests = [];
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.goto(url.href);
      for (const name of ['Альфа', 'Бета', 'Гамма']) {
        const add = await page.request.post(new URL('/api/add/' + encodeURIComponent(name), url).href);
        assert.equal(add.status(), 200);
      }
      await page.reload();
      const card = id => page.locator('[data-id=' + id + ']');
      for (const [id, note] of [['t1', 'Первая'], ['t2', 'Вторая'], ['t3', 'Третья']]) {
        await card(id).getByRole('button', { name: 'Редактировать карточку' }).click();
        await page.locator('#edit-card-description').fill(note);
        await page.locator('#edit-submit').click();
        await page.locator('#edit-dialog').waitFor({ state: 'hidden' });
        await card(id).locator('summary').waitFor();
      }
      page.on('request', request => {
        if (request.method() === 'POST') requests.push(new URL(request.url()).pathname);
      });
      const summary = id => card(id).locator('summary');
      const toggle = async id => {
        await summary(id).focus();
        await page.keyboard.press('Enter');
      };
      await toggle('t1');
      await toggle('t2');
      let resume;
      let started;
      const paused = new Promise(resolve => { resume = resolve; });
      const intercepted = new Promise(resolve => { started = resolve; });
      await page.route('**/api/move/t1/doing', async route => {
        started();
        await paused;
        await route.continue();
      });
      await card('t1').getByRole('button', { name: 'Переместить в Doing' }).click();
      await intercepted;
      try {
        await toggle('t2');
        await toggle('t3');
      } finally {
        resume();
      }
      await page.locator('#doing [data-id=t1]').waitFor();
      const openIds = () => page.locator('.card:has(.card-details[open])').evaluateAll(
        nodes => nodes.map(node => node.dataset.id).sort(),
      );
      assert.deepEqual(await openIds(), ['t1', 't3'], 'restore the disclosures open immediately before render');
      assert.equal(await summary('t3').evaluate(node => node === document.activeElement), true);
      assert.deepEqual(requests, ['/api/move/t1/doing']);
      assert.deepEqual(errors, []);
      if (process.env.DM_BOARD_DETAILS_SCREENSHOT) await page.screenshot({ path: process.env.DM_BOARD_DETAILS_SCREENSHOT });
      await page.reload();
      await page.locator('#doing [data-id=t1]').waitFor();
      assert.deepEqual(await openIds(), [], 'view state is not persisted to disk');
      let finishSame;
      let sawSame;
      const heldSame = new Promise(resolve => { finishSame = resolve; });
      const seenSame = new Promise(resolve => { sawSame = resolve; });
      await page.route('**/api/move/t2/doing', async route => {
        sawSame();
        await heldSame;
        await route.continue();
      });
      await card('t2').getByRole('button', { name: 'Переместить в Doing' }).click();
      await seenSame;
      try {
        await toggle('t2');
        assert.equal(await summary('t2').evaluate(node => node === document.activeElement), true);
      } finally {
        finishSame();
      }
      await page.locator('#doing [data-id=t2]').waitFor();
      assert.deepEqual(await openIds(), ['t2']);
      assert.equal(await summary('t2').evaluate(node => node === document.activeElement), true,
        'keep focus on the Details control reached during this card’s own move');
      if (process.env.DM_BOARD_DETAILS_FOCUS_SCREENSHOT) {
        await card('t2').scrollIntoViewIfNeeded();
        await page.screenshot({ path: process.env.DM_BOARD_DETAILS_FOCUS_SCREENSHOT });
      }
      await page.keyboard.press('Enter');
      assert.deepEqual(await openIds(), []);
      assert.deepEqual(requests, ['/api/move/t1/doing', '/api/move/t2/doing']);
      assert.deepEqual(errors, []);
      console.log('DEV1940_OPEN_DETAILS_FOCUS_PASS');
    });
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
