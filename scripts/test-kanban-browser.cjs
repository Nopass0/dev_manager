// Use only a disposable dm board instance. This test creates and moves cards.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

const url = new URL(process.env.DM_BOARD_TEST_URL || 'http://127.0.0.1:19117/');
assert.equal(url.protocol, 'http:');
assert.equal(url.hostname, '127.0.0.1');

async function run() {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined });
  try {
    const page = await browser.newPage({ viewport: { width: 1200, height: 790 } });
    const failures = [];
    page.on('pageerror', error => failures.push(error.message));
    const initial = await page.request.get(new URL('/api/tasks', url).href);
    assert.equal(initial.status(), 200);
    assert.deepEqual(await initial.json(), [], 'Use a new, empty, disposable board');
    await page.goto(url.href);
    for (const [name, id] of [['Alpha', 't1'], ['Beta', 't2'], ['Gamma', 't3']]) {
      await page.locator('#nt').fill(name);
      await page.locator('#nt').press('Enter');
      await page.locator('[data-id="' + id + '"]').waitFor({ timeout: 5000 });
    }
    await page.locator('[data-id="t3"]').getByRole('button', { name: 'Переместить в Doing' }).click();
    const card = id => page.locator('[data-id="' + id + '"]');
    await card('t3').waitFor({ timeout: 5000 });

    async function drag(id, target) {
      const sent = page.waitForResponse(response =>
        response.request().method() === 'POST' && response.url().includes('/api/move/' + id + '/')
      );
      await card(id).dragTo(card(target), {
        sourcePosition: { x: 16, y: 10 },
        targetPosition: { x: 80, y: 3 },
      });
      assert.equal((await sent).status(), 200);
    }

    async function order(where, titles) {
      await page.waitForFunction(([where, titles]) =>
        JSON.stringify([...document.querySelectorAll('#' + where + ' .title')].map(node => node.textContent))
          === JSON.stringify(titles), [where, titles], { timeout: 5000 }
      );
      assert.deepEqual(await page.locator('#' + where + ' .title').allTextContents(), titles);
    }

    await order('todo', ['Alpha', 'Beta']);
    await order('doing', ['Gamma']);
    await drag('t2', 't1');
    await order('todo', ['Beta', 'Alpha']);
    await drag('t1', 't3');
    await order('doing', ['Alpha', 'Gamma']);
    await order('todo', ['Beta']);
    await page.reload();
    await order('doing', ['Alpha', 'Gamma']);
    await order('todo', ['Beta']);

    assert.equal((await page.request.post(new URL('/api/move/t2/done/t3', url).href)).status(), 409);
    await page.route('**/api/move/t2/done', route => route.fulfill({ status: 500, body: '{}' }));
    await card('t2').getByRole('button', { name: 'Переместить в Done' }).click();
    await page.getByRole('status').getByText('Изменение не сохранено.', { exact: false }).waitFor();
    await order('todo', ['Beta']);
    await order('done', []);
    await page.unroute('**/api/move/t2/done');
    await page.locator('#nt').fill('Проверка');
    await page.locator('#nt').press('Enter');
    await order('todo', ['Beta', 'Проверка']);
    await page.reload();
    await order('todo', ['Beta', 'Проверка']);

    if (process.env.DM_BOARD_TEST_SCREENSHOT) {
      await page.screenshot({ path: process.env.DM_BOARD_TEST_SCREENSHOT });
    }
    // Create a tall, disposable column, then use an actual pointer drag.
    for (let i = 1; i <= 20; i++) {
      const result = await page.request.post(new URL('/api/add/' + 'Scroll-' + i, url).href);
      assert.equal(result.status(), 200);
    }
    await page.reload();
    await page.locator('#todo').getByText('Scroll-20', { exact: true }).waitFor();
    await page.evaluate(() => {
      window.scrollTo(0, 0);
      const scrollBy = window.scrollBy.bind(window);
      window.testDragScrollCalls = 0;
      window.scrollBy = (...args) => {
        window.testDragScrollCalls++;
        return scrollBy(...args);
      };
    });
    const topCard = await card('t2').boundingBox();
    assert.ok(topCard);
    const x = topCard.x + 70;
    const startY = topCard.y + 10;
    const edgeY = page.viewportSize().height - 56;
    await page.mouse.move(x, startY);
    await page.mouse.down();
    await page.mouse.move(x, startY + 24, { steps: 4 });
    await page.waitForSelector('.card.dragging');
    await page.mouse.move(x, edgeY);
    await page.waitForTimeout(120);
    await page.mouse.move(x + 1, edgeY);
    await page.waitForFunction(() => scrollY > 125 && window.testDragScrollCalls >= 2,
      undefined, { timeout: 6000 });
    await page.evaluate(() => document.addEventListener('drop', event => {
      window.observedDrop = {
        status: event.target.closest('.column')?.dataset.status,
        anchor: document.querySelector('#todo .drop-before')?.dataset.id || '',
      };
    }, { capture: true, once: true }));
    const centerY = Math.floor(page.viewportSize().height / 2);
    await page.mouse.move(x, centerY, { steps: 5 });
    await page.waitForTimeout(120);
    await page.mouse.move(x, centerY + 4);
    const saved = page.waitForResponse(response => response.request().method() === 'POST'
      && new URL(response.url()).pathname.startsWith('/api/move/t2/todo'));
    await page.mouse.up();
    const res = await saved;
    assert.equal(res.status(), 200);
    const {status, anchor} = await page.evaluate(() => window.observedDrop);
    assert.equal(status, 'todo');
    assert.equal(new URL(res.url()).pathname, '/api/move/t2/todo' + (anchor ? '/' + anchor : ''));
    await page.reload();
    await page.waitForFunction(({ anchor }) => {
      const cards = [...document.querySelectorAll('#todo .card')].map(card => card.dataset.id);
      if (!anchor) return cards.at(-1) === 't2';
      return cards.includes('t2') && cards.indexOf(anchor) === cards.indexOf('t2') + 1;
    }, { anchor });
    if (process.env.DM_BOARD_SCROLL_SCREENSHOT) {
      await card('t2').scrollIntoViewIfNeeded();
      await page.screenshot({ path: process.env.DM_BOARD_SCROLL_SCREENSHOT });
    }
    // Drop onto the visible hint itself, not a pre-existing card.
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
    const hint = page.locator('.col-done .column-empty');
    await hint.waitFor({ state: 'visible' });
    const done = page.locator('.col-done');
    const doneBox = await done.boundingBox();
    const hintBox = await hint.boundingBox();
    assert.ok(doneBox && hintBox);
    if (process.env.DM_BOARD_EMPTY_SCREENSHOT) {
      await page.screenshot({ path: process.env.DM_BOARD_EMPTY_SCREENSHOT });
    }
    const targetPosition = {
      x: hintBox.x - doneBox.x + hintBox.width / 2,
      y: hintBox.y - doneBox.y + hintBox.height / 2,
    };
    const intoEmpty = page.waitForResponse(response => response.request().method() === 'POST'
      && new URL(response.url()).pathname === '/api/move/t3/done');
    await card('t3').dragTo(done, { sourcePosition: { x: 16, y: 10 }, targetPosition });
    assert.equal((await intoEmpty).status(), 200);
    await order('doing', ['Alpha']);
    await order('done', ['Gamma']);
    assert.equal(await hint.isVisible(), false);
    await page.reload();
    await order('done', ['Gamma']);
    assert.equal(await hint.isVisible(), false);

    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    assert.deepEqual(failures, []);
    console.log('PASS: real drag, edge scroll, exact drop into an empty column, reload, stale anchor, simulated save error, UTF-8, narrow viewport');
  } finally {
    await browser.close();
  }
}

run().catch(error => {
  console.error(error);
  process.exit(1);
});
