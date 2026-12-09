// Use only a disposable, empty loopback dm board. This test creates 104 cards.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');

const url = new URL(process.env.DM_BOARD_TEST_URL || 'http://127.0.0.1:19120/');
assert.equal(url.protocol, 'http:');
assert.equal(url.hostname, '127.0.0.1');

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
                        ...Array.from({length: 100}, (_, index) => 'Задача ' + index)]) {
      await post('/api/add/' + encodeURIComponent(name));
    }
    const initial = await read();
    const cafe = initial.find(task => task.title === 'café task');
    await post('/api/move/' + encodeURIComponent(cafe.id) + '/doing');
    const seeded = await read();
    await page.goto(url.href);
    await page.waitForFunction(() => document.querySelectorAll('.card').length === 104);

    const search = page.getByRole('searchbox', {name: 'Поиск по названиям'});
    const visible = page.locator('.card:visible .title');
    const counts = page.locator('.column-count');
    assert.deepEqual(await counts.allTextContents(), ['103', '1', '0']);
    await search.fill('  CAFE\u0301  ');
    assert.deepEqual(await visible.allTextContents(), ['CAFÉ', 'café task']);
    assert.deepEqual(await counts.allTextContents(), ['1/103', '1/1', '0/0']);
    assert.equal(await page.locator('.card:visible[draggable=true]').count(), 0);
    assert.equal(await page.locator('.card:visible button:enabled').count(), 0);
    assert.equal(await search.evaluate(node => node === document.activeElement), true);
    assert.deepEqual(await read(), seeded);
    if (process.env.DM_BOARD_SEARCH_SCREENSHOT) {
      await page.screenshot({path: process.env.DM_BOARD_SEARCH_SCREENSHOT});
    }

    await search.fill('несуществующая');
    assert.equal(await visible.count(), 0);
    assert.match(await page.locator('#board-search-status').textContent(), /Найдено: 0 из 104/);
    await search.press('Escape');
    assert.equal(await search.inputValue(), '');
    assert.equal(await visible.count(), 104);
    assert.deepEqual(await counts.allTextContents(), ['103', '1', '0']);
    assert.equal(await page.locator('.card[draggable=true]').count(), 104);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);

    await page.reload();
    await page.waitForFunction(() => document.querySelectorAll('.card').length === 104);
    assert.deepEqual(await read(), seeded);
    const dom = await page.locator('.card').evaluateAll(nodes => nodes.map(node => node.dataset.id));
    assert.deepEqual(dom, ['todo','doing','done'].flatMap(status =>
      seeded.filter(task => task.status === status).map(task => task.id)));
    assert.deepEqual(errors, []);
    console.log('PASS: 104 cards, Unicode search, counts, Escape, no reordering or writes, mobile width');
  } finally {
    await browser.close();
  }
}

run().catch(error => { console.error(error); process.exit(1); });
