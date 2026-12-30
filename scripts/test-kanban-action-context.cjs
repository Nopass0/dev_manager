const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

async function verify(url, cwd) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const titles = ['Метка Ω — первая', 'Метка β — вторая'];
    for (const title of titles) {
      assert.equal((await page.request.post(new URL('/api/add/' + encodeURIComponent(title), url).href)).status(), 200);
    }
    assert.equal((await page.request.post(new URL('/api/move/t2/doing', url).href)).status(), 200);
    const boardPath = path.join(cwd, '.dm', 'board.json');
    const persisted = await readFile(boardPath);
    const writes = [];
    page.on('request', request => { if (request.method() === 'POST') writes.push(new URL(request.url()).pathname); });
    await page.goto(url.href);
    const first = page.locator('[data-id=t1]');
    const second = page.locator('[data-id=t2]');
    await second.waitFor();
    const session = await page.context().newCDPSession(page);
    await session.send('Accessibility.enable');
    const axNode = async selector => {
      const {root} = await session.send('DOM.getDocument');
      const {nodeId} = await session.send('DOM.querySelector', {nodeId: root.nodeId, selector});
      assert.ok(nodeId, selector);
      const {nodes} = await session.send('Accessibility.getPartialAXTree', {nodeId, fetchRelatives: false});
      assert.equal(nodes.length, 1, selector);
      return nodes[0];
    };
    async function verifyCard(id, title) {
      const prefix = `[data-id=${id}]`;
      const article = await axNode(prefix);
      assert.equal(article.name?.value, title);
      const edit = await axNode(prefix + ' .edit-card');
      assert.equal(edit.name.value, 'Редактировать карточку');
      assert.equal(edit.description?.value, title);
      const remove = await axNode(prefix + ' .del');
      assert.equal(remove.name.value, 'Удалить карточку');
      assert.equal(remove.description?.value, title);
    }
    await verifyCard('t1', titles[0]);
    await verifyCard('t2', titles[1]);
    const search = page.getByRole('searchbox');
    await search.fill('Метка');
    await search.press('Enter');
    assert.equal(await first.locator('.edit-card').evaluate(el => el === document.activeElement), true);
    await first.locator('.edit-card').press('ArrowDown');
    assert.equal(await second.locator('.edit-card').evaluate(el => el === document.activeElement), true);
    assert.deepEqual(writes, []);
    assert.deepEqual(await readFile(boardPath), persisted);
    await search.fill('');
    await first.getByRole('button', {name: 'Переместить в Doing'}).click();
    await page.locator('#doing [data-id=t1]').waitFor();
    assert.deepEqual(writes, ['/api/move/t1/doing']);
    assert.deepEqual(await page.locator('#doing .title').allTextContents(), [titles[1], titles[0]]);
    await verifyCard('t1', titles[0]);
    await verifyCard('t2', titles[1]);
    await page.reload();
    await page.locator('#doing [data-id=t1]').waitFor();
    await verifyCard('t1', titles[0]);
    await verifyCard('t2', titles[1]);
    assert.equal(await page.locator('.title[id]').evaluateAll(els => new Set(els.map(x => x.id)).size), 2);
    assert.deepEqual(writes, ['/api/move/t1/doing']);
    console.log('PASS: Chromium accessibility descriptions follow real cards across search, move and reload');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => { console.error(error); process.exitCode = 1; });
