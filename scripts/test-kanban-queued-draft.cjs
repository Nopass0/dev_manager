// Starts its own disposable empty dm board on loopback.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function testBoard(origin) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH});
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const added = [];
    const failed = [];
    page.on('pageerror', error => failed.push(error.message));
    page.on('request', request => {
      if (request.method() === 'POST') added.push(decodeURIComponent(new URL(request.url()).pathname));
    });
    const read = async () => {
      const response = await page.request.get(new URL('/api/tasks', origin).href);
      assert.ok(response.ok());
      return response.json();
    };
    assert.deepEqual(await read(), [], 'Use a fresh fixture');
    await page.goto(origin.href);
    const input = page.locator('#nt');
    const submit = page.locator('#board-add-submit');
    await page.waitForFunction(() => !document.getElementById('board-add-submit').disabled);

    let release;
    const heldResponse = new Promise(resolve => { release = resolve; });
    let seen;
    const committed = new Promise(resolve => { seen = resolve; });
    try {
      await page.route('**/api/add/**', async route => {
        const response = await route.fetch();
        seen(response.status());
        await heldResponse;
        await route.fulfill({ response });
      }, { times: 1 });

      const saved = 'Первая задача';
      const draft = 'Вторая задача, ещё не сохранена';
      await input.fill(saved);
      await input.press('Enter');
      let wait;
      try {
        assert.equal(await Promise.race([committed, new Promise((_, reject) => {
          wait = setTimeout(() => reject(new Error('first POST timeout')), 5000);
        })]), 200);
      } finally {
        clearTimeout(wait);
      }
      assert.deepEqual((await read()).map(row => row.title), [saved]);
      assert.ok(await submit.isDisabled());
      await input.fill(draft);
      await input.press('Enter');
      assert.deepEqual(added, ['/api/add/' + saved]);
      release();
      await page.waitForFunction(() => !document.getElementById('board-add-submit').disabled);
      await page.getByText(saved, {exact: true}).waitFor();
      assert.equal(await input.inputValue(), draft);
      assert.ok(await input.evaluate(node => document.activeElement === node));
      assert.deepEqual((await read()).map(row => row.title), [saved]);

      await input.press('Enter');
      await page.getByText(draft, {exact: true}).waitFor();
      await page.waitForFunction(() => document.getElementById('nt').value === '');
      assert.deepEqual(added, ['/api/add/' + saved, '/api/add/' + draft]);
      assert.deepEqual((await read()).map(row => row.title), [saved, draft]);
      await page.reload();
      await page.getByText(draft, {exact: true}).waitFor();
      assert.deepEqual(await page.locator('.card .title').allTextContents(), [saved, draft]);

      // Inject one rejected write, never forwarding it to the isolated server.
      // The error must leave a draft and must not trigger an automatic retry.
      const recoverable = 'Карточка после ошибки';
      await page.route('**/api/add/**', route => route.fulfill({status: 500, body: 'test'}), {times: 1});
      await input.fill(recoverable);
      await input.press('Enter');
      await page.waitForFunction(() => document.getElementById('message').textContent.includes('Изменение не сохранено.'));
      assert.equal(await input.inputValue(), recoverable);
      assert.equal(await submit.isDisabled(), false);
      assert.deepEqual(added, ['/api/add/' + saved, '/api/add/' + draft, '/api/add/' + recoverable]);
      assert.deepEqual((await read()).map(row => row.title), [saved, draft]);
      await input.press('Enter');
      await page.getByText(recoverable, {exact: true}).waitFor();
      assert.deepEqual(added, ['/api/add/' + saved, '/api/add/' + draft,
        '/api/add/' + recoverable, '/api/add/' + recoverable]);
      await page.reload();
      await page.getByText(recoverable, {exact: true}).waitFor();
      assert.deepEqual(await page.locator('.card .title').allTextContents(), [saved, draft, recoverable]);
      assert.deepEqual(failed, []);
      console.log('KANBAN_QUEUED_DRAFT_PASS');
    } finally {
      release();
    }
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, testBoard).catch(error => { console.error(error); process.exitCode = 1; });
