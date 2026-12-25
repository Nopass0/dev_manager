const assert = require('node:assert/strict');
const {mkdir, readFile, writeFile} = require('node:fs/promises');
const path = require('node:path');
const {chromium} = require('playwright');
const {withBoard} = require('./kanban-test-board.cjs');

function checksum(text) {
  const fold = (seed, bytes) => {
    for (const byte of bytes) seed = BigInt.asUintN(64, (seed ^ BigInt(byte)) * 0x100000001b3n);
    return seed.toString(16).padStart(16, '0');
  };
  const bytes = Buffer.from(text, 'utf8');
  return fold(0xcbf29ce484222325n, bytes) + fold(0x84222325cbf29ce4n, bytes.reverse());
}

async function verify(origin, cwd) {
  const board = path.join(cwd, '.dm', 'board.json');
  const tasks = [];
  for (const [prefix, count, status] of [['s', 5, 'todo'], ['d', 5, 'doing'], ['f', 2, 'done']]) {
    for (let i = 1; i <= count; i++) {
      tasks.push({id: prefix + i, title: prefix + i, description: 'Details ' + prefix + i,
        status, tags: ['fixture'], priority: 0});
    }
  }
  const json = JSON.stringify({tasks}, null, 2);
  await mkdir(path.dirname(board), {recursive: true});
  const original = checksum(json) + '\n' + json;
  await writeFile(board, original, {flag: 'wx'});
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 1200, height: 800}, reducedMotion: 'reduce'});
    const posts = [], errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', r => { if (r.method() === 'POST') posts.push(new URL(r.url()).pathname); });
    await page.goto(origin.href);
    await page.locator('[data-id=s1]').waitFor();
    const ids = status => page.locator('#' + status + ' .card').evaluateAll(rows => rows.map(r => r.dataset.id));
    const card = id => page.locator('[data-id=' + id + ']');
    await card('d1').locator('.card-details summary').click();
    assert.equal(await card('d1').locator('.card-details').evaluate(el => el.open), true);
    await page.evaluate(() => { window.oldRows = new Map([...document.querySelectorAll('.card')].map(row => [row.dataset.id, row])); });
    assert.deepEqual(await readFile(board, 'utf8'), original);

    await card('s1').getByRole('button', {name: 'Переместить в Doing'}).click();
    await page.locator('#doing [data-id=s1]').waitFor();
    assert.deepEqual(await ids('todo'), ['s2', 's3', 's4', 's5']);
    assert.deepEqual(await ids('doing'), ['d1', 'd2', 'd3', 'd4', 'd5', 's1']);
    assert.equal(await card('d1').locator('.card-details').evaluate(el => el.open), true);
    const reused = id => card(id).evaluate(node => window.oldRows.get(node.dataset.id) === node);
    for (const id of ['s3', 'd1', 'd2', 'f1']) assert.equal(await reused(id), true, 'stable row ' + id);
    for (const id of ['s1', 's2', 'd4', 'd5']) assert.equal(await reused(id), false, 'changed movement anchors ' + id);

    // The reused row still owns current move controls and exact destination anchors.
    await card('d2').getByRole('button', {name: 'Опустить карточку'}).click();
    await page.waitForFunction(() => [...document.querySelectorAll('#doing .card')].map(r => r.dataset.id).join(',') === 'd1,d3,d2,d4,d5,s1');
    assert.deepEqual(await ids('doing'), ['d1', 'd3', 'd2', 'd4', 'd5', 's1']);
    const validLabels = await page.locator('.card').evaluateAll(rows => {
      const labels = new Set();
      return rows.every(row => {
        const id = row.getAttribute('aria-labelledby');
        if (!id || labels.has(id)) return false;
        labels.add(id);
        return document.getElementById(id) === row.querySelector('.title')
          && [...row.querySelectorAll('.actions button')].every(b => b.getAttribute('aria-describedby') === id);
      });
    });
    assert.equal(validLabels, true);
    assert.deepEqual(posts, ['/api/move/s1/doing', '/api/move/d2/doing/d4']);
    assert.deepEqual(errors, []);
    const saved = await readFile(board);
    const result = (await (await page.request.get(new URL('/api/tasks', origin).href)).json()).map(t => [t.id, t.status]);
    await page.reload();
    await page.locator('#doing [data-id=s1]').waitFor();
    assert.deepEqual(await ids('doing'), ['d1', 'd3', 'd2', 'd4', 'd5', 's1']);
    assert.deepEqual((await (await page.request.get(new URL('/api/tasks', origin).href)).json()).map(t => [t.id, t.status]), result);
    assert.deepEqual(await readFile(board), saved);
    assert.equal(posts.length, 2);
    console.log('PASS: stable row identity, fresh move anchors, unique labels, exact persisted order');
  } finally { await browser.close(); }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
