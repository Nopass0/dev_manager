// Launch a disposable real backend; Chromium tabs both use its ordinary UI.
const assert = require('node:assert/strict');
const { mkdir, readFile, writeFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

function legacyChecksum(json) {
  const bytes = Buffer.from(json, 'utf8');
  const fold = (seed, data) => {
    for (const byte of data) seed = BigInt.asUintN(64, (seed ^ BigInt(byte)) * 0x100000001b3n);
    return seed.toString(16).padStart(16, '0');
  };
  return fold(0xcbf29ce484222325n, bytes) + fold(0x84222325cbf29ce4n, bytes.reverse());
}

async function verify(origin, cwd) {
  const dir = path.join(cwd, '.dm');
  const board = path.join(dir, 'board.json');
  const initial = {tasks: [
    {id: 't1', title: 'Последняя карточка с меткой', tags: ['CAFÉ'], priority: 7, status: 'todo'},
    {id: 't2', title: 'Карточка с другой меткой', tags: ['другая'], status: 'todo'},
    {id: 't3', title: 'Карточка без метки', status: 'doing'},
  ]};
  const json = JSON.stringify(initial, null, 2);
  await mkdir(dir, {recursive: true});
  await writeFile(board, legacyChecksum(json) + '\n' + json, {flag: 'wx'});

  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const observer = await browser.newPage({viewport: {width: 390, height: 844}});
    const writer = await browser.newPage({viewport: {width: 1100, height: 780}});
    const posts = [], errors = [];
    const api = suffix => new URL(suffix, origin).href;
    for (const page of [observer, writer]) page.on('pageerror', error => errors.push(error.message));
    observer.on('request', req => {
      if (req.method() === 'POST') posts.push(new URL(req.url()).pathname);
    });
    await Promise.all([observer.goto(origin.href), writer.goto(origin.href)]);
    const first = page => page.locator('[data-id=t1]');
    await Promise.all([first(observer).waitFor(), first(writer).waitFor()]);
    const tags = observer.getByLabel('Метка', {exact: true});
    const priority = observer.getByLabel('Приоритет', {exact: true});
    await tags.selectOption('café');
    await priority.selectOption('7');
    const shown = () => observer.locator('.card:not([hidden])').evaluateAll(cards => cards.map(n => n.dataset.id));
    assert.deepEqual(await shown(), ['t1']);

    await first(observer).locator('.edit-card').press('Enter');
    const dialog = observer.locator('#edit-dialog');
    await dialog.waitFor();
    await dialog.getByLabel('Название').fill('Несохранённый заголовок');

    const deleted = writer.waitForResponse(r => r.url() === api('/api/delete/t1') && r.request().method() === 'POST');
    await first(writer).getByRole('button', {name: 'Удалить карточку'}).click();
    assert.equal((await deleted).status(), 200);
    await first(writer).waitFor({state: 'detached'});
    const afterWrite = await readFile(board);
    assert.equal(await tags.inputValue(), 'café', 'observer is still on its own filter');

    const stale = observer.waitForResponse(r => r.url() === api('/api/edit/t1') && r.request().method() === 'POST');
    await dialog.locator('#edit-submit').click();
    assert.equal((await stale).status(), 404);
    await dialog.getByText('Карточка изменилась в другой вкладке.', {exact: false}).waitFor();
    assert.equal(await dialog.getByLabel('Название').inputValue(), 'Несохранённый заголовок');
    assert.equal(await dialog.locator('#edit-submit').isDisabled(), true);

    await observer.keyboard.press('Escape');
    await dialog.waitFor({state: 'hidden'});
    assert.equal(await tags.inputValue(), 'café', 'deleted last matching card must not clear the selected tag');
    assert.equal(await tags.locator('option:checked').textContent(), 'Метка больше не используется: CAFÉ');
    assert.equal(await priority.inputValue(), '7', 'the missing priority must remain selected as well');
    assert.equal(await priority.locator('option:checked').textContent(), 'Приоритет больше не используется: 7');
    assert.deepEqual(await shown(), [], 'the observer must not silently broaden the list');
    await tags.selectOption('');
    assert.deepEqual(await shown(), [], 'the missing priority alone must not broaden the list');
    await tags.selectOption('café');
    assert.equal(await observer.locator('#board-search').evaluate(node => node === document.activeElement), true);

    if (process.env.DM_BOARD_MISSING_TAG_SCREENSHOT) {
      await observer.screenshot({path: process.env.DM_BOARD_MISSING_TAG_SCREENSHOT});
    }
    await observer.getByRole('button', {name: 'Сбросить фильтры'}).press('Enter');
    assert.equal(await tags.inputValue(), '');
    assert.equal(await priority.inputValue(), '');
    assert.deepEqual(await shown(), ['t2', 't3']);
    assert.deepEqual(posts, ['/api/edit/t1'], 'a refresh or Reset must not write again');
    assert.deepEqual(await readFile(board), afterWrite);
    assert.deepEqual(errors, []);
    console.log('PASS: two native dm-backed Chromium tabs keep missing tag and priority until keyboard Reset');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
