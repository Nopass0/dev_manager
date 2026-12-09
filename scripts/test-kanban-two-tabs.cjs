// Use only a disposable empty dm board; this test changes its fixture cards.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');

const origin = new URL(process.env.DM_BOARD_TEST_URL || 'http://127.0.0.1:19121/');
assert.equal(origin.protocol, 'http:');
assert.equal(origin.hostname, '127.0.0.1');

async function run() {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined });
  try {
    const a = await browser.newPage({ viewport: { width: 1100, height: 780 } });
    const b = await browser.newPage();
    const errors = [];
    for (const page of [a, b]) page.on('pageerror', error => errors.push(error.message));
    const api = path => new URL(path, origin).href;
    const tasks = () => a.request.get(api('/api/tasks')).then(r => r.json());
    assert.deepEqual(await tasks(), [], 'Use a fresh test board');
    for (const name of ['Верстка', 'Тест', 'Документация']) {
      assert.equal((await a.request.post(api('/api/add/' + encodeURIComponent(name)))).status(), 200);
    }
    for (const id of ['t2', 't3']) {
      assert.equal((await a.request.post(api('/api/move/' + id + '/doing'))).status(), 200);
    }
    await Promise.all([a.goto(origin.href), b.goto(origin.href)]);
    const domOrder = (page, column) => page.locator('#' + column + ' .card').evaluateAll(nodes => nodes.map(card => card.dataset.id));
    const button = a.locator('[data-id=t1]').getByRole('button', { name: 'Переместить в выбранную позицию' });
    const dialog = a.getByRole('dialog', { name: 'Переместить карточку' });
    const position = dialog.getByLabel('Позиция');
    const submit = dialog.getByRole('button', { name: 'Переместить', exact: true });
    const open = async anchor => {
      await button.focus();
      await a.keyboard.press('Enter');
      await dialog.waitFor();
      await dialog.getByLabel('Колонка').selectOption('doing');
      await position.selectOption(anchor);
    };
    await open('t2');
    await b.locator('[data-id=t2]').getByRole('button', { name: 'Переместить в Done' }).click();
    await b.locator('#done [data-id=t2]').waitFor();
    assert.deepEqual(await domOrder(a, 'doing'), ['t2', 't3'], 'tab A starts stale');

    const writes = [];
    a.on('request', r => {
      if (r.method() === 'POST') writes.push(new URL(r.url()).pathname);
    });
    const rejected = a.waitForResponse(r => r.url() === api('/api/move/t1/doing/t2') && r.request().method() === 'POST');
    await submit.click();
    assert.equal((await rejected).status(), 409);
    await dialog.getByRole('status').getByText('Доска обновлена.', { exact: false }).waitFor();
    await a.waitForFunction(() => document.activeElement?.id === 'move-before');
    assert.deepEqual(writes, ['/api/move/t1/doing/t2'], 'must not retry a changed selection automatically');
    assert.deepEqual(await domOrder(a, 'done'), ['t2']);
    assert.deepEqual(await domOrder(a, 'doing'), ['t3']);
    assert.deepEqual(await domOrder(a, 'todo'), ['t1']);
    assert.deepEqual(await position.locator('option').evaluateAll(items => items.map(option => option.value)), ['', 't3']);
    assert.equal((await tasks()).find(task => task.id === 't1').status, 'todo');

    if (process.env.DM_BOARD_CONFLICT_SCREENSHOT) {
      await a.screenshot({ path: process.env.DM_BOARD_CONFLICT_SCREENSHOT });
    }
    await a.keyboard.press('Escape');
    await dialog.waitFor({ state: 'hidden' });
    await a.waitForFunction(() => document.activeElement?.getAttribute('aria-label') === 'Переместить в выбранную позицию');
    await open('t3');
    await submit.click();
    await dialog.waitFor({ state: 'hidden' });
    await a.locator('#doing [data-id=t1]').waitFor();
    await a.reload();
    await a.locator('#doing [data-id=t1]').waitFor();
    assert.deepEqual(await domOrder(a, 'doing'), ['t1', 't3']);
    assert.deepEqual(await domOrder(a, 'done'), ['t2']);
    assert.deepEqual(writes, ['/api/move/t1/doing/t2', '/api/move/t1/doing/t3']);
    assert.deepEqual(errors, []);
    console.log('PASS: two real tabs, stale anchor rejected, get current board, no retry, focus, new anchor and reload');
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
