// Use only a disposable empty dm board instance. The test creates and moves cards.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');

const url = new URL(process.env.DM_BOARD_TEST_URL || 'http://127.0.0.1:19119/');
assert.equal(url.protocol, 'http:');
assert.equal(url.hostname, '127.0.0.1');

async function run() {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined });
  try {
    const page = await browser.newPage({ viewport: { width: 1100, height: 800 }, reducedMotion: 'reduce' });
    const errors = [];
    const moves = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => {
      const path = new URL(request.url()).pathname;
      if (request.method() === 'POST' && path.startsWith('/api/move/')) moves.push(path);
    });
    const list = () => page.request.get(new URL('/api/tasks', url).href).then(response => response.json());
    assert.deepEqual(await list(), []);
    for (const name of ['Альфа', 'Бета', 'Гамма']) {
      assert.equal((await page.request.post(new URL('/api/add/' + encodeURIComponent(name), url).href)).status(), 200);
    }
    assert.equal((await page.request.post(new URL('/api/move/t2/doing', url).href)).status(), 200);
    assert.equal((await page.request.post(new URL('/api/move/t3/doing', url).href)).status(), 200);
    await page.goto(url.href);

    const alpha = page.locator('[data-id=t1]');
    const trigger = alpha.getByRole('button', { name: 'Переместить в выбранную позицию' });
    const dialog = page.getByRole('dialog', { name: 'Переместить карточку' });
    const column = dialog.getByLabel('Колонка');
    const position = dialog.getByLabel('Позиция');
    const submit = dialog.getByRole('button', { name: 'Переместить', exact: true });
    const open = async () => {
      await trigger.focus();
      await page.keyboard.press('Enter');
      await dialog.waitFor();
      await page.waitForFunction(() => document.activeElement.id === 'move-column');
      assert.equal(await dialog.locator('#move-subject').textContent(), 'Альфа');
    };

    await open();
    assert.equal(await submit.isDisabled(), true, 'the current position is not a write');
    await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'hidden' });
    assert.equal(await trigger.evaluate(node => node === document.activeElement), true);
    assert.deepEqual(moves, []);

    await open();
    await page.keyboard.press('ArrowDown');
    assert.equal(await column.inputValue(), 'doing');
    // Commit the native selection by leaving the control; Chromium builds may emit
    // change on blur rather than during ArrowDown.
    await page.keyboard.press('Tab');
    await page.waitForFunction(() => document.activeElement?.id === 'move-before');
    await page.waitForFunction(() =>
      Array.from(document.querySelector('#move-before').options).some(option => option.value === 't2'));
    await page.keyboard.press('ArrowDown');
    await page.waitForFunction(() => document.querySelector('#move-before').value === 't2');
    assert.equal(await position.inputValue(), 't2');
    if (process.env.DM_BOARD_DIALOG_SCREENSHOT) {
      await page.screenshot({ path: process.env.DM_BOARD_DIALOG_SCREENSHOT });
    }

    // Keep POST in flight so a repeat key can't save a second time.
    let continueMove;
    const held = new Promise(resolve => { continueMove = resolve; });
    await page.route('**/api/move/t1/doing/t2', async route => {
      await held;
      await route.continue();
    });
    await submit.focus();
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.querySelector('#move-submit').disabled);
    await page.keyboard.press('Enter');
    await page.keyboard.press('Escape');
    assert.equal(await dialog.isVisible(), true, 'pending write cannot be cancelled ambiguously');
    continueMove();
    await dialog.waitFor({ state: 'hidden' });
    await page.waitForFunction(() => document.activeElement?.dataset?.id === 't1');
    assert.deepEqual(moves, ['/api/move/t1/doing/t2']);
    assert.deepEqual(await page.locator('#doing .title').allTextContents(), ['Альфа', 'Бета', 'Гамма']);
    await page.reload();
    await page.waitForFunction(() => document.querySelectorAll('#doing .card').length === 3);
    assert.deepEqual(await page.locator('#doing .title').allTextContents(), ['Альфа', 'Бета', 'Гамма']);

    // A native select can temporarily point to another column and come
    // back. The original anchor must be restored, not replaced by "end".
    const beforeRoundTrip = await list();
    const previousMoves = [...moves];
    await open();
    assert.equal(await column.inputValue(), 'doing');
    assert.equal(await position.inputValue(), 't2');
    assert.equal(await submit.isDisabled(), true);
    await page.keyboard.press('ArrowDown');
    assert.equal(await column.inputValue(), 'done');
    await page.waitForFunction(() => !document.querySelector('#move-submit').disabled);
    await page.keyboard.press('ArrowUp');
    assert.equal(await column.inputValue(), 'doing');
    await page.waitForFunction(() => document.querySelector('#move-before').value === 't2'
      && document.querySelector('#move-submit').disabled);
    if (process.env.DM_BOARD_ROUNDTRIP_SCREENSHOT) {
      await page.screenshot({ path: process.env.DM_BOARD_ROUNDTRIP_SCREENSHOT });
    }
    await page.keyboard.press('Tab');
    await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'hidden' });
    await page.waitForFunction(() => document.activeElement?.closest('.card')?.dataset.id === 't1');
    assert.deepEqual(moves, previousMoves, 'returning to the original position never sends POST');
    assert.deepEqual(await list(), beforeRoundTrip);
    await page.reload();
    await page.waitForFunction(() => document.querySelectorAll('#doing .card').length === 3);
    assert.deepEqual(await page.locator('#doing .title').allTextContents(), ['Альфа', 'Бета', 'Гамма']);

    await open();
    await column.selectOption('done');
    await page.route('**/api/move/t1/done', route => route.fulfill({ status: 500, body: '{}' }));
    await submit.click();
    await dialog.getByRole('status').getByText('Изменение не сохранено.', { exact: false }).waitFor();
    assert.equal(await column.inputValue(), 'done');
    assert.equal(await submit.isEnabled(), true);
    assert.equal((await list()).find(task => task.id === 't1').status, 'doing');
    assert.deepEqual(moves, ['/api/move/t1/doing/t2', '/api/move/t1/done']);
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    const bounds = await dialog.boundingBox();
    assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= 390);
    await dialog.getByRole('button', { name: 'Отмена' }).click();
    await dialog.waitFor({ state: 'hidden' });
    assert.equal(await trigger.evaluate(node => node === document.activeElement), true);
    // Retry the rejected empty-column move as a new explicit keyboard action.
    // The server must receive exactly one fresh POST, now with no before-card.
    await page.unroute('**/api/move/t1/done');
    await open();
    await column.selectOption('done');
    await page.waitForFunction(() => document.querySelector('#move-before').options.length === 1);
    assert.equal(await position.inputValue(), '');
    const emptyHint = page.locator('.col-done .column-empty');
    assert.equal(await emptyHint.isVisible(), true);
    await submit.focus();
    await page.keyboard.press('Enter');
    await dialog.waitFor({ state: 'hidden' });
    await page.waitForFunction(() => document.activeElement?.dataset?.id === 't1');
    assert.equal(await emptyHint.isVisible(), false);
    assert.deepEqual(moves, ['/api/move/t1/doing/t2', '/api/move/t1/done', '/api/move/t1/done']);
    assert.equal((await list()).find(task => task.id === 't1').status, 'done');
    await page.reload();
    await page.waitForFunction(() => document.querySelector('#done .card')?.dataset.id === 't1');
    assert.deepEqual(await page.locator('#done .title').allTextContents(), ['Альфа']);
    assert.equal(await emptyHint.isVisible(), false);
    assert.deepEqual(errors, []);
    console.log('PASS: keyboard, Escape, exact before-card position, single save, focus, failed save and explicit empty-column retry, reload, narrow viewport');
  } finally {
    await browser.close();
  }
}

run().catch(error => {
  console.error(error);
  process.exit(1);
});
