const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(origin, cwd) {
  const browser = await chromium.launch({
    headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined,
  });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, reducedMotion: 'no-preference' });
    const tasks = async () => (await page.request.get(new URL('api/tasks', origin).href)).json();
    assert.deepEqual(await tasks(), []);
    assert.equal((await page.request.post(new URL('api/add/' + encodeURIComponent('Без анимации'), origin).href)).status(), 200);
    const board = path.join(cwd, '.dm', 'board.json');
    const before = await readFile(board);
    const writes = [], errors = [];
    page.on('request', request => {
      if (request.method() === 'POST') writes.push(new URL(request.url()).pathname);
    });
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(origin.href);

    const card = page.locator('[data-id=t1]');
    const trigger = card.getByRole('button', { name: 'Переместить в выбранную позицию' });
    const dialog = page.getByRole('dialog', { name: 'Переместить карточку' });
    const column = dialog.getByLabel('Колонка');
    const submit = dialog.getByRole('button', { name: 'Переместить', exact: true });
    const controls = () => trigger.evaluate(control => [control, document.querySelector('.add-bar button')].map(node =>
      getComputedStyle(node).transitionDuration.split(',').map(value => Number.parseFloat(value))));
    await trigger.waitFor();
    assert.ok((await controls()).every(values => values.length > 0 && values.some(value => value > 0)));

    await trigger.focus();
    await page.keyboard.press('Enter');
    await dialog.waitFor();
    await column.selectOption('doing');
    await column.focus();
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.waitForFunction(() => matchMedia('(prefers-reduced-motion: reduce)').matches);
    assert.ok((await controls()).every(values => values.length > 0 && values.every(value => value === 0)));
    assert.equal(await column.inputValue(), 'doing');
    assert.equal(await column.evaluate(node => document.activeElement === node), true);
    assert.deepEqual(writes, []);
    assert.deepEqual(await readFile(board), before);

    // Cancel after the live media change. Reopening starts from the saved column,
    // not the discarded destination, with the reduced transitions still in force.
    await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'hidden' });
    assert.equal(await trigger.evaluate(node => document.activeElement === node), true);
    assert.deepEqual(writes, []);
    assert.deepEqual(await readFile(board), before);
    await page.keyboard.press('Enter');
    await dialog.waitFor();
    assert.equal(await column.inputValue(), 'todo');
    assert.ok((await controls()).every(values => values.every(value => value === 0)));
    await column.selectOption('doing');
    assert.deepEqual(writes, []);

    await submit.focus();
    await page.keyboard.press('Enter');
    await dialog.waitFor({ state: 'hidden' });
    await page.waitForFunction(() => document.activeElement?.closest('.card')?.dataset.id === 't1');
    assert.deepEqual(writes, ['/api/move/t1/doing']);
    assert.equal((await tasks()).find(task => task.id === 't1').status, 'doing');

    await page.reload();
    await page.locator('#doing [data-id=t1]').waitFor();
    assert.ok((await controls()).every(values => values.every(value => value === 0)));
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    assert.ok((await controls()).every(values => values.some(value => value > 0)));
    assert.deepEqual(writes, ['/api/move/t1/doing']);
    assert.deepEqual(errors, []);
    console.log('DM_KANBAN_LIVE_REDUCED_MOTION_PASS');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
