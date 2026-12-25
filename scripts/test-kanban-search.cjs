// Use only a disposable, empty loopback dm board. This test creates 104 or 1,000 cards.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');

const url = new URL(process.env.DM_BOARD_TEST_URL || 'http://127.0.0.1:19120/');
assert.equal(url.protocol, 'http:');
assert.equal(url.hostname, '127.0.0.1');
const size = Number(process.env.DM_BOARD_SEARCH_SIZE || 104);
assert.ok([104, 1000].includes(size), 'DM_BOARD_SEARCH_SIZE must be 104 or 1000');
const countsBefore = [String(size - 1), '1', '0'];

async function run() {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}, reducedMotion: 'reduce'});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const read = () => page.request.get(new URL('/api/tasks', url).href).then(response => response.json());
    const post = async (path) => assert.equal((await page.request.post(new URL(path, url).href)).status(), 200);
    assert.deepEqual(await read(), []);
    for (const name of ['CAFÉ', 'Другое', 'café task', 'W'.repeat(100),
                        ...Array.from({length: size - 4}, (_, index) => 'Задача ' + index)]) {
      await post('/api/add/' + encodeURIComponent(name));
    }
    const initial = await read();
    const cafe = initial.find(task => task.title === 'café task');
    await post('/api/move/' + encodeURIComponent(cafe.id) + '/doing');
    const seeded = await read();
    await page.goto(url.href);
    await page.waitForFunction(size => document.querySelectorAll('.card').length === size, size);

    const search = page.getByRole('searchbox', {name: 'Поиск по названию, описанию и меткам'});
    const jump = page.locator('#board-jump-results');
    assert.equal(await jump.isVisible(), false);
    const visible = page.locator('.card:visible .title');
    const counts = page.locator('.column-count');
    assert.deepEqual(await counts.allTextContents(), countsBefore);
    const emptyHint = column => page.locator(`.col-${column} .column-empty`);
    assert.match(await emptyHint('done').textContent(), /Сюда можно переместить/);
    assert.equal(await emptyHint('todo').isVisible(), false);
    assert.equal(await emptyHint('doing').isVisible(), false);
    assert.equal(await emptyHint('done').evaluate(node => getComputedStyle(node).pointerEvents), 'none');
    await search.fill('  CAFE\u0301  ');
    assert.deepEqual(await visible.allTextContents(), ['CAFÉ', 'café task']);
    assert.deepEqual(await counts.allTextContents(), [`1/${size - 1}`, '1/1', '0/0']);
    assert.equal(await page.locator('.card:visible[draggable=true]').count(), 0);
    assert.equal(await page.locator('.card:visible button:enabled:not(.edit-card)').count(), 0);
    assert.equal(await page.locator('.card:visible .edit-card:enabled').count(), 2);
    assert.equal(await search.evaluate(node => node === document.activeElement), true);
    assert.deepEqual(await read(), seeded);
    if (process.env.DM_BOARD_SEARCH_SCREENSHOT) {
      await page.screenshot({path: process.env.DM_BOARD_SEARCH_SCREENSHOT});
    }

    // An equivalent filter must not perform DOM writes or replace card nodes.
    const equivalent = await search.evaluate(field => {
      const ids = [...document.querySelectorAll('.card')];
      const visible = ids.filter(card => !card.hidden);
      const watcher = new MutationObserver(() => {});
      watcher.observe(document.body, {subtree: true, attributes: true, childList: true, characterData: true});
      field.value = 'café';
      field.dispatchEvent(new Event('input', {bubbles: true}));
      const mutations = watcher.takeRecords().length;
      watcher.disconnect();
      const after = [...document.querySelectorAll('.card')];
      return {
        mutations,
        sameCards: ids.every((card, index) => card === after[index]),
        sameVisible: visible.every((card, index) => card === after.filter(row => !row.hidden)[index]),
        searchHasFocus: document.activeElement === field,
      };
    });
    assert.deepEqual(equivalent, {mutations: 0, sameCards: true, sameVisible: true, searchHasFocus: true});
    assert.deepEqual(await read(), seeded);

    // Enter goes to the first visible card without opening its editor or changing the file.
    await search.press('Enter');
    const focusedEdit = page.locator('.card:visible .edit-card').first();
    assert.equal(await focusedEdit.evaluate(node => node === document.activeElement), true);
    assert.equal(await page.locator('dialog[open]').count(), 0);
    assert.deepEqual(await read(), seeded);

    assert.equal(await jump.isEnabled(), true);
    await jump.click();
    assert.equal(await focusedEdit.evaluate(node => node === document.activeElement), true);
    assert.equal(await page.locator('dialog[open]').count(), 0);
    assert.deepEqual(await read(), seeded);

    await search.fill('несуществующая');
    await search.press('Enter');
    assert.equal(await search.evaluate(node => node === document.activeElement), true);
    assert.equal(await visible.count(), 0);
    assert.equal(await jump.isVisible(), true);
    assert.equal(await jump.isDisabled(), true);
    assert.equal(await emptyHint('todo').textContent(), 'Нет совпадений в этой колонке.');
    assert.equal(await emptyHint('doing').textContent(), 'Нет совпадений в этой колонке.');
    assert.equal(await emptyHint('done').textContent(), 'В колонке пока нет карточек.');
    assert.equal(await emptyHint('todo').isVisible(), true);
    assert.equal(await emptyHint('done').isVisible(), true);
    assert.match(await page.locator('#board-search-status').textContent(), new RegExp(`Найдено: 0 из ${size}`));
    await search.press('Escape');
    assert.equal(await search.inputValue(), '');
    assert.equal(await visible.count(), size);
    assert.equal(await emptyHint('todo').isVisible(), false);
    assert.match(await emptyHint('done').textContent(), /Сюда можно переместить/);
    assert.deepEqual(await counts.allTextContents(), countsBefore);
    assert.equal(await page.locator('.card[draggable=true]').count(), size);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);

    assert.equal(await jump.isVisible(), false);
    const priority = page.getByLabel('Приоритет', {exact: true});
    await priority.selectOption('0');
    assert.equal(await jump.isEnabled(), true);
    await jump.click();
    assert.equal(await focusedEdit.evaluate(node => node === document.activeElement), true);
    assert.equal(await visible.count(), size);
    assert.deepEqual(await read(), seeded);

    await page.reload();
    await page.waitForFunction(size => document.querySelectorAll('.card').length === size, size);
    assert.deepEqual(await read(), seeded);
    const dom = await page.locator('.card').evaluateAll(nodes => nodes.map(node => node.dataset.id));
    assert.deepEqual(dom, ['todo','doing','done'].flatMap(status =>
      seeded.filter(task => task.status === status).map(task => task.id)));
    // Measure synchronous handler + DOM update only; seeding/network and
    // presentation are separate and deliberately excluded.
    const timings = await search.evaluate((field, size) => {
      const elapsed = [];
      for (let i = 0; i < 10; i += 1) {
        const query = i % 2 === 0 ? 'CAFE\u0301' : '';
        field.value = query;
        const t = performance.now();
        field.dispatchEvent(new Event('input', {bubbles: true}));
        const found = [...document.querySelectorAll('.card')].filter(card => !card.hidden).length;
        if (found !== (query ? 2 : size)) throw new Error(`Unexpected search count ${found}`);
        if (i > 0) elapsed.push(performance.now() - t);
      }
      return elapsed;
    }, size);
    timings.sort((a, b) => a - b);
    assert.deepEqual(await read(), seeded);
    console.log(JSON.stringify({size, samples: timings.length, filterDomP50Ms: timings[4], filterDomMaxMs: timings.at(-1)}));
    assert.deepEqual(errors, []);
    console.log(`PASS: ${size} cards, Unicode search, counts, Escape, no reordering or writes, mobile width`);
  } finally {
    await browser.close();
  }
}

run().catch(error => { console.error(error); process.exit(1); });
