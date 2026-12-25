const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(url, cwd) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    for (const title of ['Угол A', 'Другая задача', 'Угол B']) {
      assert.equal((await page.request.post(new URL('/api/add/' + encodeURIComponent(title), url).href)).status(), 200);
    }
    assert.equal((await page.request.post(new URL('/api/move/t3/doing', url).href)).status(), 200);
    const boardPath = path.join(cwd, '.dm', 'board.json');
    const source = await readFile(boardPath);
    const writes = [];
    page.on('request', request => {
      if (request.method() === 'POST') writes.push(new URL(request.url()).pathname);
    });
    await page.goto(url.href);
    await page.locator('#doing [data-id=t3]').waitFor();
    const session = await page.context().newCDPSession(page);
    await session.send('Accessibility.enable');
    async function column(status, title, description) {
      const selector = `.column[data-status="${status}"]`;
      const {root} = await session.send('DOM.getDocument');
      const {nodeId} = await session.send('DOM.querySelector', {nodeId: root.nodeId, selector});
      const {nodes} = await session.send('Accessibility.getPartialAXTree', {nodeId, fetchRelatives: false});
      assert.equal(nodes.length, 1, selector);
      assert.equal(nodes[0].role?.value, 'region', selector);
      // Chromium includes the visual uppercase transform in the computed name.
      assert.equal(nodes[0].name?.value.toUpperCase(), title.toUpperCase());
      assert.equal(nodes[0].description?.value, description);
      const sameTitle = new RegExp('^' + title + '$', 'i');
      const region = page.getByRole('region', {name: sameTitle});
      assert.equal(await region.getByRole('heading', {name: sameTitle}).count(), 1);
      return region;
    }
    const search = page.getByRole('searchbox');
    const todo = await column('todo', 'Todo', 'Карточек: 2');
    await column('doing', 'In Progress', 'Карточек: 1');
    await column('done', 'Done', 'Карточек: 0');
    await search.fill('Угол');
    await column('todo', 'Todo', 'Показано карточек: 1 из 2');
    await column('doing', 'In Progress', 'Показано карточек: 1 из 1');
    await column('done', 'Done', 'Показано карточек: 0 из 0');
    assert.equal(await todo.locator('.column-count').innerText(), '1/2');
    assert.deepEqual(writes, []);
    assert.deepEqual(await readFile(boardPath), source);
    await search.fill('');
    await todo.getByRole('button', {name: 'Переместить в Doing'}).first().click();
    await page.locator('#doing [data-id=t1]').waitFor();
    await column('todo', 'Todo', 'Карточек: 1');
    await column('doing', 'In Progress', 'Карточек: 2');
    assert.deepEqual(writes, ['/api/move/t1/doing']);
    await page.reload();
    await page.locator('#doing [data-id=t1]').waitFor();
    await column('doing', 'In Progress', 'Карточек: 2');
    assert.deepEqual(await page.locator('#doing .title').allTextContents(), ['Угол B', 'Угол A']);
    assert.deepEqual(writes, ['/api/move/t1/doing']);
    console.log('PASS: Chromium named Kanban regions expose exact counts before filter, after filter, and after saved move and reload');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
