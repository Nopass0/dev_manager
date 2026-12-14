// Combined filters, focus and exact persistence while a real board move is pending.
const assert = require('node:assert/strict');
const {mkdir, writeFile, readFile} = require('node:fs/promises');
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
  const tasks = [
    {id: 'one', title: 'Первая карточка', tags: ['релиз'], priority: 7, status: 'todo'},
    {id: 'two', title: 'Выпуск Web', tags: ['релиз'], priority: 7, status: 'todo'},
    {id: 'three', title: 'Выпуск Web для CLI', tags: ['инструменты'], priority: 7, status: 'todo'},
    {id: 'four', title: 'Выпуск Web документация', tags: ['релиз'], priority: 2, status: 'todo'},
  ];
  const serialized = JSON.stringify({ tasks }, null, 2);
  await mkdir(path.dirname(board), {recursive: true});
  await writeFile(board, legacyChecksum(serialized) + '\n' + serialized, {flag: 'wx'});
  const initial = await readFile(board);

  const browser = await chromium.launch({headless:true, executablePath:process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const context = await browser.newContext({viewport:{width:1050,height:780}, serviceWorkers:'block'});
    await context.route('**/*', route => new URL(route.request().url()).origin === origin.origin
      ? route.continue() : route.abort('blockedbyclient'));
    const page = await context.newPage();
    await page.goto(origin.href);
    const card = id => page.locator('[data-id=' + id + ']');
    await card('one').waitFor();
    const search = page.getByRole('searchbox');
    const tag = page.getByLabel('Метка', {exact:true});
    const priority = page.getByLabel('Приоритет', {exact:true});
    const shown = () => page.locator('.card:not([hidden])').evaluateAll(cards => cards.map(n=>n.dataset.id));
    const post = [], errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => {
      if (request.method() === 'POST') post.push(new URL(request.url()).pathname);
    });

    const move = '/api/move/one/doing';
    const target = new URL(move, origin).href;
    let arrived, release;
    const seen = new Promise(resolve => {arrived=resolve;});
    const gate = new Promise(resolve => {release=resolve;});
    await page.route(target, async route => {
      arrived();
      await gate;
      await route.continue();
    });
    try {
      await card('one').getByRole('button', {name:'Переместить в Doing'}).press('Enter');
      await seen;
      await tag.selectOption('релиз');
      await priority.selectOption('7');
      await search.fill('WEB');
      assert.equal(await search.evaluate(el=>document.activeElement===el),true);
      assert.deepEqual(await shown(),['two']);
      assert.deepEqual(await readFile(board),initial,'server has not received the delayed write yet');
      const response = page.waitForResponse(r=>r.url()===target && r.request().method()==='POST');
      release();
      assert.equal((await response).status(),200);
      await page.locator('#doing [data-id=one]').waitFor({state:'attached'});

      assert.deepEqual(await shown(),['two']);
      assert.equal(await search.inputValue(),'WEB');
      assert.equal(await tag.inputValue(),'релиз');
      assert.equal(await priority.inputValue(),'7');
      assert.equal(await search.evaluate(el=>document.activeElement===el),true);
      assert.equal(await card('two').evaluate(el=>el.draggable),false);
      assert.equal(await card('two').getByRole('button',{name:'Удалить карточку'}).isDisabled(),true);
      assert.deepEqual(post,[move]);
      const committed = await readFile(board);
      assert.notDeepEqual(committed,initial);
      if (process.env.DM_BOARD_FILTER_SCREENSHOT) {
        await page.screenshot({path:process.env.DM_BOARD_FILTER_SCREENSHOT});
      }

      await page.locator('#board-clear-filters').press('Enter');
      assert.equal(await search.evaluate(el=>document.activeElement===el),true);
      assert.deepEqual(await shown(),['two','three','four','one']);
      await page.reload();
      await page.locator('#doing [data-id=one]').waitFor();
      assert.deepEqual(await shown(),['two','three','four','one']);
      const remote = await page.request.get(new URL('/api/tasks',origin).href);
      assert.equal(remote.status(),200);
      const expected = tasks.map(task=>({...task,status:task.id==='one'?'doing':task.status}));
      const fields = t => [t.id,t.title,t.status,t.priority,t.tags];
      assert.deepEqual((await remote.json()).map(fields).sort(),expected.map(fields).sort());
      assert.deepEqual(await readFile(board),committed,'neither filters nor reload wrote the board');
      assert.deepEqual(post,[move],'the move was not replayed');
      assert.deepEqual(errors,[]);
    } finally {
      release();
    }
  } finally {
    await browser.close();
  }
  console.log('DEV0940_FILTER_FOCUS_ONE_WRITE_EXACT_PACKAGED_BOARD_PASS');
}

withBoard(process.env.DM_BINARY,verify).catch(error=>{console.error(error);process.exitCode=1;});
