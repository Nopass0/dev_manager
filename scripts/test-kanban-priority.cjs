const assert = require('node:assert/strict');
const {mkdir, readFile, writeFile} = require('node:fs/promises');
const path = require('node:path');
const {chromium} = require('playwright');
const {withBoard} = require('./kanban-test-board.cjs');

function legacyChecksum(json) {
  const bytes = Buffer.from(json, 'utf8');
  const fold = (seed, data) => {
    for (const byte of data) seed = BigInt.asUintN(64, (seed ^ BigInt(byte)) * 0x100000001b3n);
    return seed.toString(16).padStart(16, '0');
  };
  return fold(0xcbf29ce484222325n, bytes) + fold(0x84222325cbf29ce4n, bytes.reverse());
}

async function verify(origin, cwd) {
  const board = path.join(cwd, '.dm', 'board.json');
  const json = JSON.stringify({tasks: [
    {id: 'one', title: 'Выпуск API', description: 'Проверка Café\nготова', tags: ['релиз'], priority: 7, status: 'todo'},
    {id: 'two', title: 'Выпуск Web', tags: ['релиз'], priority: 2, status: 'todo'},
    {id: 'three', title: 'Выпуск CLI', tags: ['инструменты', 'CAFÉ'], priority: 7, status: 'doing'},
    {id: 'four', title: 'Документация', tags: ['релиз'], status: 'done'},
  ]}, null, 2);
  await mkdir(path.dirname(board), {recursive: true});
  await writeFile(board, legacyChecksum(json) + '\n' + json, {flag: 'wx'});
  const initial = await readFile(board);
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const writes = [], errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', req => { if (req.method() === 'POST') writes.push(req.url()); });
    await page.goto(origin.href);
    await page.locator('[data-id=one]').waitFor();
    const priority = page.getByLabel('Приоритет', {exact: true});
    const tag = page.getByLabel('Метка', {exact: true});
    const search = page.getByRole('searchbox');
    const shown = () => page.locator('.card:not([hidden])').evaluateAll(cards => cards.map(n => n.dataset.id));
    assert.deepEqual(await priority.locator('option').evaluateAll(opts => opts.map(o => o.value)), ['', '0', '2', '7']);
    // A single case-insensitive NFC query finds text in collapsed descriptions
    // and partial labels, but never joins text across two separate fields.
    await search.fill('  CAFE\u0301  ');
    assert.deepEqual(await shown(), ['one', 'three']);
    assert.equal(await page.locator('.card-details[open]').count(), 0);
    if (process.env.DM_BOARD_METADATA_SCREENSHOT) {
      await page.screenshot({path: process.env.DM_BOARD_METADATA_SCREENSHOT, fullPage: true});
    }
    await search.fill('афе'); // Cyrillic e is not equal to Latin e.
    assert.deepEqual(await shown(), []);
    await search.fill('api проверка');
    assert.deepEqual(await shown(), []);
    await search.fill('фé');
    assert.deepEqual(await shown(), []);
    await search.fill('afé');
    assert.deepEqual(await shown(), ['one', 'three']);
    await tag.selectOption('релиз');
    assert.deepEqual(await shown(), ['one']);
    await priority.selectOption('2');
    assert.deepEqual(await shown(), []);
    await search.press('Escape');
    assert.deepEqual(await shown(), ['two']);
    assert.equal(await tag.inputValue(), 'релиз');
    assert.equal(await priority.inputValue(), '2');
    await page.locator('#board-clear-filters').press('Enter');
    assert.deepEqual(await shown(), ['one', 'two', 'three', 'four']);
    assert.deepEqual(await writes, []);
    assert.deepEqual(await readFile(board), initial);

    await priority.selectOption('7');
    assert.deepEqual(await shown(), ['one', 'three']);
    await tag.selectOption('релиз');
    assert.deepEqual(await shown(), ['one']);
    await search.fill('WEB');
    assert.deepEqual(await shown(), []);
    await search.press('Escape');
    assert.equal(await priority.inputValue(), '7');
    assert.equal(await tag.inputValue(), 'релиз');
    assert.deepEqual(await shown(), ['one']);
    assert.equal(await page.locator('[data-id=one]').evaluate(card => card.draggable), false);
    assert.equal(await page.locator('[data-id=one]').getByRole('button', {name: 'Удалить карточку'}).isDisabled(), true);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    if (process.env.DM_BOARD_PRIORITY_SCREENSHOT) await page.screenshot({path: process.env.DM_BOARD_PRIORITY_SCREENSHOT});
    await page.locator('#board-clear-filters').press('Enter');
    assert.equal(await priority.inputValue(), '');
    assert.equal(await tag.inputValue(), '');
    assert.deepEqual(await shown(), ['one', 'two', 'three', 'four']);
    assert.equal(await search.evaluate(el => el === document.activeElement), true);
    await priority.selectOption('0');
    assert.deepEqual(await shown(), ['four']);
    assert.deepEqual(writes, []);
    assert.deepEqual(await readFile(board), initial);
    assert.deepEqual(errors, []);
    console.log('PASS: metadata search, label/priority intersection, unset priority, reset and byte-identical board');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
