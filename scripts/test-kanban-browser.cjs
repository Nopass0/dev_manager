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
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    assert.deepEqual(failures, []);
    console.log('PASS: real drag, reload, stale anchor, simulated save error, UTF-8, narrow viewport');
  } finally {
    await browser.close();
  }
}

run().catch(error => {
  console.error(error);
  process.exit(1);
});
