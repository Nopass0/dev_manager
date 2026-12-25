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

    // Both tabs edit the same acknowledged starting text. A stale save must
    // never silently overwrite the other tab or throw away the local draft.
    await b.reload();
    const editedCard = page => page.locator('#doing [data-id=t1]');
    const editor = page => page.locator('#edit-dialog');
    const title = page => editor(page).getByLabel('Название');
    const note = page => editor(page).getByLabel('Описание');
    const editSubmit = page => editor(page).locator('#edit-submit');
    for (const page of [a, b]) {
      await editedCard(page).locator('.edit-card').click();
      await editor(page).waitFor();
      assert.equal(await title(page).inputValue(), 'Верстка');
    }
    await title(a).fill('Локальный черновик');
    await note(a).fill('Текст первой вкладки\nНе отправлять повторно');
    await title(b).fill('Сохранено в другой вкладке');
    await note(b).fill('Победившее описание');
    const bSaved = b.waitForResponse(r => r.url() === api('/api/edit/t1') && r.request().method() === 'POST');
    await editSubmit(b).click();
    assert.equal((await bSaved).status(), 200);
    await editor(b).waitFor({ state: 'hidden' });
    const aRejected = a.waitForResponse(r => r.url() === api('/api/edit/t1') && r.request().method() === 'POST');
    await editSubmit(a).click();
    assert.equal((await aRejected).status(), 409);
    await editor(a).getByText('Карточка изменилась в другой вкладке.', { exact: false }).waitFor();
    assert.equal(await title(a).inputValue(), 'Локальный черновик');
    assert.equal(await note(a).inputValue(), 'Текст первой вкладки\nНе отправлять повторно');
    assert.equal(await editSubmit(a).isDisabled(), true);
    assert.deepEqual(writes, ['/api/move/t1/doing/t2', '/api/move/t1/doing/t3', '/api/edit/t1']);
    const current = (await tasks()).find(task => task.id === 't1');
    assert.equal(current.title, 'Сохранено в другой вкладке');
    assert.equal(current.description, 'Победившее описание');
    assert.equal(current.status, 'doing');
    if (process.env.DM_BOARD_EDIT_CONFLICT_SCREENSHOT) {
      await a.screenshot({ path: process.env.DM_BOARD_EDIT_CONFLICT_SCREENSHOT });
    }
    await a.keyboard.press('Escape');
    await editor(a).waitFor({ state: 'hidden' });
    await editedCard(a).getByText(current.title, { exact: true }).waitFor();
    await a.waitForFunction(() => document.activeElement?.classList.contains('edit-card'));
    await a.reload();
    await editedCard(a).getByText(current.title, { exact: true }).waitFor();
    assert.deepEqual(await domOrder(a, 'doing'), ['t1', 't3']);

    // Reopen intentionally from refreshed server state. Keep the remote title
    // and reapply only a chosen portion of the previously rejected local text.
    await editedCard(a).locator('.edit-card').click();
    await editor(a).waitFor();
    assert.equal(await title(a).inputValue(), current.title);
    assert.equal(await note(a).inputValue(), current.description);
    const reapplied = 'Сохранённое описание\nДополнение первой вкладки';
    await note(a).fill(reapplied);
    const mergedText = a.waitForResponse(r => r.url() === api('/api/edit/t1') && r.request().method() === 'POST');
    await editSubmit(a).click();
    assert.equal((await mergedText).status(), 200);
    await editor(a).waitFor({ state: 'hidden' });
    await a.waitForFunction(() => document.activeElement?.classList.contains('edit-card'));
    assert.deepEqual(writes, ['/api/move/t1/doing/t2', '/api/move/t1/doing/t3', '/api/edit/t1', '/api/edit/t1']);
    await b.reload();
    await editedCard(b).getByText(current.title, { exact: true }).waitFor();
    assert.deepEqual(await domOrder(b, 'doing'), ['t1', 't3']);
    const settled = (await tasks()).find(task => task.id === 't1');
    assert.equal(settled.title, current.title);
    assert.equal(settled.description, reapplied);
    assert.equal(settled.status, current.status);
    // Editing is independent of DnD's search guard. Renaming a matching
    // card out of the filter must not change the filter or strand focus.
    const search = a.getByRole('searchbox', { name: 'Поиск по названию, описанию и меткам' });
    await search.fill(current.title);
    await a.waitForFunction(() =>
      [...document.querySelectorAll('.card:not([hidden])')].map(card => card.dataset.id).join() === 't1');
    const card = editedCard(a);
    await card.locator('.edit-card').click();
    await editor(a).waitFor();
    const renamed = 'Проверка после переименования';
    await title(a).fill(renamed);
    const filteredSave = a.waitForResponse(r => r.url() === api('/api/edit/t1') && r.request().method() === 'POST');
    await editSubmit(a).click();
    assert.equal((await filteredSave).status(), 200);
    await editor(a).waitFor({ state: 'hidden' });
    await a.waitForFunction(() => document.activeElement?.id === 'board-search');
    assert.equal(await search.inputValue(), current.title);
    assert.equal(await card.isVisible(), false);
    assert.equal(await a.locator('.card:not([hidden])').count(), 0);
    assert.equal(writes.length, 5);
    assert.equal(writes.at(-1), '/api/edit/t1');
    await a.keyboard.press('Escape');
    await a.waitForFunction(() => document.querySelector('#board-search').value === '');
    await card.getByText(renamed, { exact: true }).waitFor();
    assert.deepEqual(await domOrder(a, 'doing'), ['t1', 't3']);
    assert.deepEqual(await domOrder(a, 'done'), ['t2']);
    assert.equal((await tasks()).find(task => task.id === 't1').description, reapplied);
    assert.equal(writes.length, 5, 'clearing the filter is not a mutation');
    assert.deepEqual(errors, []);
    console.log('PASS: two real tabs, stale anchor rejected, get current board, no retry, focus, new anchor and reload; stale edit keeps local draft and remote text');
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
