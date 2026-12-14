// One exact save with an unrelated column left alive; a later external edit
// must still replace that column's old snapshot and closures.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(origin) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 1100, height: 780}});
    await page.route('**/*', route => new URL(route.request().url()).origin === origin.origin
      ? route.continue() : route.abort());
    const api = path => new URL(path, origin).href;
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const post = async path => assert.equal((await page.request.post(api(path))).status(), 200);
    const stored = async () => {
      const result = await page.request.get(api('/api/tasks'));
      assert.equal(result.status(), 200);
      return await result.json();
    };
    for (const name of ['First', 'Second', 'Separate']) await post('/api/add/' + name);
    await post('/api/move/t3/done');
    await page.goto(origin.href);
    const separate = page.locator('#done [data-id=t3]');
    await separate.waitFor();
    const handle = await separate.elementHandle();
    const edit = separate.getByRole('button', {name: 'Редактировать карточку'});
    const editHandle = await edit.elementHandle();

    const posts = [];
    page.on('request', req => { if (req.method() === 'POST') posts.push(new URL(req.url()).pathname); });
    let observed, release;
    const started = new Promise(resolve => { observed = resolve; });
    const gate = new Promise(resolve => { release = resolve; });
    const firstMove = '/api/move/t1/doing';
    await page.route(api(firstMove), async route => {
      observed();
      await gate;
      await route.continue();
    });
    try {
      await page.locator('#todo [data-id=t1]').getByRole('button', {name: 'Переместить в Doing'}).press('Enter');
      await started;
      await edit.focus();
    } finally {
      release();
    }
    await page.locator('#doing [data-id=t1]').waitFor();
    assert.equal(await handle.evaluate(node => node.isConnected), true, 'unchanged column must keep its row');
    assert.equal(await editHandle.evaluate(node => node === document.activeElement), true);
    assert.deepEqual(posts, [firstMove]);
    assert.deepEqual((await stored()).map(t => [t.id, t.status]).sort(),
      [['t1', 'doing'], ['t2', 'todo'], ['t3', 'done']]);

    // A different column snapshot must be rebuilt. The next save cannot leave
    // the old DOM or stale edit handler behind.
    await post('/api/add/Replacement');
    await post('/api/delete/t3');
    await post('/api/move/t4/done');
    const secondMove = '/api/move/t2/doing';
    await page.locator('#todo [data-id=t2]').getByRole('button', {name: 'Переместить в Doing'}).click();
    const replacement = page.locator('#done [data-id=t4]');
    await replacement.waitFor();
    assert.equal(await handle.evaluate(node => node.isConnected), false);
    assert.equal(await replacement.locator('.title').textContent(), 'Replacement');
    const saved = await stored();
    await page.reload();
    await replacement.waitFor();
    assert.deepEqual(await stored(), saved);
    assert.deepEqual(posts, [firstMove, secondMove]);
    assert.deepEqual(errors, []);
    console.log('PASS: unchanged DOM and focus preserved; changed column refreshes; two exact saves');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
