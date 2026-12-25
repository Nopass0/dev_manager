// Creates its own old-format fixture and launches a local dm; never opens a real project.
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs/promises');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { setTimeout: sleep } = require('node:timers/promises');
const { chromium } = require('playwright');

function legacyChecksum(json) {
  const bytes = Buffer.from(json, 'utf8');
  const fold = (seed, data) => {
    for (const byte of data) seed = BigInt.asUintN(64, (seed ^ BigInt(byte)) * 0x100000001b3n);
    return seed.toString(16).padStart(16, '0');
  };
  return fold(0xcbf29ce484222325n, bytes) + fold(0x84222325cbf29ce4n, bytes.reverse());
}

async function unusedPort() {
  const server = net.createServer().listen(0, '127.0.0.1');
  await once(server, 'listening');
  const port = server.address().port;
  await new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve()));
  return port;
}

async function run(binary) {
  assert.ok(binary, 'Usage: node scripts/test-kanban-legacy-board.cjs <path-to-dm>');
  const cwd = await fs.mkdtemp(path.join(os.tmpdir(), 'dm-board-legacy-'));
  const dir = path.join(cwd, '.dm');
  const board = path.join(dir, 'board.json');
  let proc;
  let closed;
  let browser;
  let logs = '';
  try {
    const port = await unusedPort();
    const origin = 'http://127.0.0.1:' + port;
    const row = (id, title, status, description, tags, priority) =>
      ({ id, title, description, status, tags, priority });
    const a = row('t8', 'Старый план', 'todo', 'Строка 1\nСтрока 2', ['release', 'язык', 'CAFÉ'], 3);
    const b = row('t3', 'Beta', 'doing', 'Keep me', ['desktop', 'RELEASE', 'cafe\u0301'], 1);
    const c = { id: 't11', title: 'Older minimal record' };
    const z = row('t1', 'Done already', 'done', '', ['archive'], 0);
    const cWithDefaults = row(c.id, c.title, 'todo', '', [], 0);
    const normalized = [a, b, cWithDefaults, z];
    const json = JSON.stringify({ tasks: [a, b, c, z] }, null, 2);
    const original = legacyChecksum(json) + '\n' + json;
    await fs.mkdir(dir);
    await fs.writeFile(board, original, { flag: 'wx' });

    proc = spawn(path.resolve(binary), ['board', String(port)], { cwd, windowsHide: true });
    closed = new Promise(resolve => proc.once('close', resolve));
    let childError;
    proc.on('error', error => { childError = error; });
    for (const stream of [proc.stdout, proc.stderr]) stream.on('data', chunk => {
      logs = (logs + chunk).slice(-4000);
    });
    const expectedBanner = 'Kanban-доска: http://localhost:' + port;
    for (let i = 0; i < 100 && !logs.includes(expectedBanner); i++) {
      if (childError || proc.exitCode !== null) throw childError || new Error('dm exited: ' + logs);
      await sleep(50);
    }
    assert.ok(logs.includes(expectedBanner), 'The child did not bind this loopback port: ' + logs);

    browser = await chromium.launch({ headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined });
    const page = await browser.newPage({ viewport: { width: 1080, height: 760 } });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const readTasks = async () => {
      const response = await page.request.get(origin + '/api/tasks');
      assert.equal(response.status(), 200);
      return response.json();
    };
    await page.goto(origin);
    await page.locator('#todo [data-id=t8]').waitFor();
    const order = column => page.locator('#' + column + ' .card').evaluateAll(nodes => nodes.map(n => n.dataset.id));
    const unchanged = async () => {
      assert.deepEqual(await order('todo'), ['t8', 't11']);
      assert.deepEqual(await order('doing'), ['t3']);
      assert.deepEqual(await readTasks(), normalized);
      assert.equal(await fs.readFile(board, 'utf8'), original);
    };
    await unchanged();

    const first = page.locator('[data-id=t8]');
    const details = first.locator('details');
    const summary = details.locator('summary');
    assert.equal(await details.evaluate(node => node.open), false);
    await summary.press('Enter');
    assert.equal(await details.evaluate(node => node.open), true);
    assert.equal(await details.locator('.card-description').textContent(), a.description);
    assert.deepEqual(await details.locator('li').allTextContents(), a.tags);
    assert.equal(await details.locator('.card-priority').textContent(), 'Приоритет: 3');
    assert.equal(await page.locator('[data-id=t11] details').count(), 0);

    // The caption is selectable text, not a drag handle; check real mouse
    // input against the first line and require the stored bytes to stay put.
    const description = details.locator('.card-description');
    const firstLine = await description.evaluate(node => {
      const range = document.createRange();
      range.setStart(node.firstChild, 0);
      range.setEnd(node.firstChild, node.textContent.indexOf('\n'));
      const {x, y, width, height} = range.getBoundingClientRect();
      return {x, y, width, height};
    });
    const dragRequests = [];
    const watchDrag = request => {
      if (request.method() !== 'GET') dragRequests.push(request.url());
    };
    page.on('request', watchDrag);
    await page.mouse.move(firstLine.x + 1, firstLine.y + firstLine.height / 2);
    await page.mouse.down();
    await page.mouse.move(firstLine.x + firstLine.width - 1,
      firstLine.y + firstLine.height / 2, {steps: 12});
    await page.mouse.up();
    assert.equal(await page.evaluate(() => window.getSelection().toString()), 'Строка 1');
    assert.equal(await page.locator('.dragging').count(), 0);
    await unchanged();
    assert.deepEqual(dragRequests, []);
    page.off('request', watchDrag);

    await summary.press('Space');
    assert.equal(await details.evaluate(node => node.open), false);
    await unchanged();

    // At a narrow viewport, Escape cancels a changed draft and restores the
    // originating edit button. Reopening must read the original description.
    await page.setViewportSize({width: 390, height: 844});
    const edit = first.locator('.edit-card');
    const editor = page.locator('#edit-dialog');
    const field = editor.locator('#edit-card-description');
    page.on('request', watchDrag);
    await edit.press('Enter');
    await editor.waitFor();
    assert.equal(await page.evaluate(() => document.activeElement.id), 'edit-card-title');
    await page.keyboard.press('Tab');
    assert.equal(await field.evaluate(node => node === document.activeElement), true);
    await page.keyboard.insertText('Временный текст');
    assert.notEqual(await field.inputValue(), a.description);
    await page.keyboard.press('Escape');
    await editor.waitFor({state: 'hidden'});
    await page.waitForFunction(() =>
      document.activeElement === document.querySelector('[data-id=t8] .edit-card'));
    await edit.press('Enter');
    await editor.waitFor();
    assert.equal(await field.inputValue(), a.description);
    const bounds = await editor.boundingBox();
    const width = await page.evaluate(() => document.documentElement.clientWidth);
    assert.ok(bounds && bounds.x >= 0 && bounds.x + bounds.width <= width);
    await page.keyboard.press('Escape');
    await editor.waitFor({state: 'hidden'});
    await unchanged();
    assert.deepEqual(dragRequests, []);
    page.off('request', watchDrag);
    await page.setViewportSize({width: 1080, height: 760});

    const tags = page.getByRole('combobox', {name: 'Метка'});
    const titles = () => page.locator('.card:visible .title').allTextContents();
    const search = page.getByRole('searchbox', {name: 'Поиск по названию, описанию и меткам'});
    const clear = page.getByRole('button', {name: 'Сбросить фильтры'});
    assert.equal(await clear.isDisabled(), true);
    assert.equal(await tags.locator('option[value=release]').count(), 1);
    assert.equal(await tags.locator('option[value="café"]').count(), 1);
    await tags.selectOption('café');
    assert.deepEqual(await titles(), [a.title, b.title]);
    await tags.selectOption('release');
    assert.deepEqual(await titles(), [a.title, b.title]);
    await search.fill('старый');
    assert.deepEqual(await titles(), [a.title]);
    assert.deepEqual(await page.locator('.column-count').allTextContents(), ['1/2', '0/1', '0/1']);
    assert.equal(await page.locator('.card:visible button:enabled:not(.edit-card)').count(), 0);
    assert.equal(await page.locator('.card:visible[draggable=true]').count(), 0);
    await unchanged();
    await search.press('Escape');
    assert.deepEqual(await titles(), [a.title, b.title]);
    assert.equal(await tags.inputValue(), 'release', 'Escape clears only the title filter');
    await search.fill('нет совпадений');
    assert.deepEqual(await titles(), []);
    await page.getByRole('textbox', {name: 'Название новой задачи'}).fill('Несохранённый черновик');
    let writesOnReset = 0;
    page.on('request', request => {
      if (request.method() !== 'GET') writesOnReset++;
    });
    await clear.press('Enter');
    assert.equal(await search.inputValue(), '');
    assert.equal(await tags.inputValue(), '');
    assert.equal(await clear.isDisabled(), true);
    assert.equal(await search.evaluate(node => node === document.activeElement), true);
    assert.equal(await page.getByRole('textbox', {name: 'Название новой задачи'}).inputValue(), 'Несохранённый черновик');
    assert.equal((await titles()).length, 4);
    assert.equal(writesOnReset, 0);
    await page.getByRole('textbox', {name: 'Название новой задачи'}).fill('');
    assert.equal(await page.locator('.card[draggable=true]').count(), 4);
    await unchanged();

    const phone = await browser.newPage({ viewport: { width: 390, height: 830 }, isMobile: true, hasTouch: true });
    await phone.goto(origin);
    const mobileDetails = phone.locator('[data-id=t8] details');
    await mobileDetails.locator('summary').tap();
    assert.equal(await mobileDetails.evaluate(node => node.open), true);
    assert.equal(await phone.evaluate(() => document.documentElement.scrollWidth), 390);
    if (process.env.DM_BOARD_DETAILS_SCREENSHOT) {
      await phone.screenshot({ path: process.env.DM_BOARD_DETAILS_SCREENSHOT, animations: 'disabled' });
    }
    await mobileDetails.locator('summary').tap();
    assert.equal(await mobileDetails.evaluate(node => node.open), false);
    const phoneTag = phone.getByRole('combobox', {name: 'Метка'});
    await phoneTag.selectOption('язык');
    assert.deepEqual(await phone.locator('.card:visible .title').allTextContents(), [a.title]);
    assert.equal(await phone.evaluate(() => document.documentElement.scrollWidth), 390);
    if (process.env.DM_BOARD_TAG_SCREENSHOT) {
      await phone.screenshot({ path: process.env.DM_BOARD_TAG_SCREENSHOT, animations: 'disabled' });
    }
    await phone.getByRole('button', {name: 'Сбросить фильтры'}).tap();
    assert.equal(await phoneTag.inputValue(), '');
    assert.equal(await phone.locator('.card:visible').count(), 4);
    assert.equal(await phone.evaluate(() => document.documentElement.scrollWidth), 390);
    await phoneTag.selectOption('язык');
    await phone.locator('[data-id=t8] .edit-card').tap();
    const mobileEdit = phone.locator('#edit-dialog[open]');
    await mobileEdit.waitFor();
    const modal = await mobileEdit.boundingBox();
    assert.ok(modal.x >= 12 && modal.x + modal.width <= 378, 'Edit modal has side margins on a small viewport');
    assert.ok((await phone.locator('#edit-cancel').boundingBox()).height >= 44);
    assert.equal(await phone.locator('#edit-card-title').inputValue(), a.title);
    assert.equal(await phone.locator('#edit-card-description').inputValue(), a.description);
    if (process.env.DM_BOARD_EDIT_SCREENSHOT) {
      await phone.screenshot({ path: process.env.DM_BOARD_EDIT_SCREENSHOT, animations: 'disabled' });
    }
    await phone.locator('#edit-cancel').tap();
    await phone.close();
    await unchanged();

    // Reserve only the disposable process's first staging name so create_new returns a real error.
    const blocked = path.join(dir, '.board-' + proc.pid + '-0.tmp');
    await fs.writeFile(blocked, 'do not overwrite', { flag: 'wx' });
    const button = page.locator('[data-id=t8]').getByRole('button', { name: 'Переместить в Doing' });
    const move = action => Promise.all([
      page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname.startsWith('/api/move/t8/')),
      action()
    ]).then(([response]) => response.status());
    assert.equal(await move(() => button.click()), 500, 'actual server save was refused');
    await page.getByRole('status').getByText('Изменение не сохранено.', { exact: false }).waitFor();
    await unchanged();
    assert.equal(await fs.readFile(blocked, 'utf8'), 'do not overwrite');
    await fs.unlink(blocked);

    const doing = page.locator('#doing [data-id=t3]');
    assert.equal(await move(() => page.locator('[data-id=t8]').dragTo(doing, {
      sourcePosition: { x: 16, y: 10 },
      targetPosition: { x: 80, y: 3 },
    })), 200);
    await page.locator('#doing [data-id=t8]').waitFor();
    assert.deepEqual(await order('doing'), ['t8', 't3']);
    await page.reload();
    await page.locator('#doing [data-id=t8]').waitFor();
    assert.deepEqual(await order('doing'), ['t8', 't3']);
    assert.deepEqual(await order('todo'), ['t11']);
    assert.deepEqual(await order('done'), ['t1']);
    const persisted = await readTasks();
    assert.equal(persisted.length, normalized.length);
    for (const expected of normalized) {
      const actual = persisted.find(task => task.id === expected.id);
      assert.deepEqual(actual, expected.id === a.id ? { ...expected, status: 'doing' } : expected);
    }
    const saved = await fs.readFile(board, 'utf8');
    const newline = saved.indexOf('\n');
    const contents = saved.slice(newline + 1);
    assert.equal(saved.slice(0, newline), legacyChecksum(contents));
    assert.deepEqual(JSON.parse(contents), { tasks: persisted, last_issued_id: 11 });
    const stale = await browser.newPage({ viewport: { width: 1080, height: 760 } });
    await stale.goto(origin);
    await stale.locator('[data-id=t11]').waitFor();
    const request = page.request;
    assert.equal((await request.post(origin + '/api/delete/t11')).status(), 200);
    assert.equal((await request.post(origin + '/api/add/' + encodeURIComponent(c.title))).status(), 200);
    const replacement = (await readTasks()).find(task => task.title === c.title);
    assert.equal(replacement.id, 't12');
    assert.equal((await stale.request.post(origin + '/api/move/t11/done')).status(), 404);
    assert.equal((await readTasks()).find(task => task.id === 't12').status, 'todo');
    await page.reload();
    await page.locator('#todo [data-id=t12]').waitFor();
    assert.equal(JSON.parse((await fs.readFile(board, 'utf8')).split('\n').slice(1).join('\n')).last_issued_id, 12);
    await stale.locator('[data-id=t8] .edit-card').click();
    await stale.locator('#edit-card-title').fill('Устаревший черновик');
    await page.locator('[data-id=t8] .edit-card').press('Enter');
    assert.equal(await page.locator('#edit-card-title').inputValue(), a.title);
    await page.locator('#edit-card-title').fill('План на выпуск');
    await page.locator('#edit-card-description').fill('Строка с <тегом>\nВторая строка');
    const editRequest = (tab, action) => Promise.all([
      tab.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/edit/t8'),
      action(),
    ]).then(([response]) => response.status());
    const failedEdit = path.join(dir, '.board-' + proc.pid + '-4.tmp');
    const beforeEdit = await fs.readFile(board, 'utf8');
    await fs.writeFile(failedEdit, 'keep', { flag: 'wx' });
    assert.equal(await editRequest(page, () => page.locator('#edit-submit').click()), 500);
    await page.locator('#edit-error').getByText('Изменение не подтверждено.', { exact: false }).waitFor();
    assert.equal(await page.locator('#edit-card-title').inputValue(), 'План на выпуск');
    assert.equal(await fs.readFile(board, 'utf8'), beforeEdit);
    await fs.unlink(failedEdit);
    assert.equal(await editRequest(page, () => page.locator('#edit-submit').click()), 200);
    await page.locator('#edit-dialog[open]').waitFor({ state: 'detached' });
    assert.equal(await page.locator(':focus').getAttribute('aria-label'), 'Редактировать карточку');
    await page.reload();
    await page.locator('[data-id=t8] .title').getByText('План на выпуск').waitFor();
    const edited = (await readTasks()).find(task => task.id === a.id);
    assert.deepEqual(edited, {...a, status: 'doing', title: 'План на выпуск', description: 'Строка с <тегом>\nВторая строка'});
    assert.deepEqual(await order('doing'), ['t8', 't3']);
    assert.equal(await editRequest(stale, () => stale.locator('#edit-submit').click()), 409);
    await stale.locator('#edit-error').getByText('Карточка изменилась', { exact: false }).waitFor();
    assert.equal(await stale.locator('#edit-card-title').inputValue(), 'Устаревший черновик');
    assert.equal(await stale.locator('#edit-submit').isDisabled(), true);
    assert.deepEqual((await readTasks()).find(task => task.id === a.id), edited);
    // Pause the actual POST locally while a keyboard user types the next card.
    // The route is released to the real dm server, with no substituted response.
    const addInput = page.getByRole('textbox', { name: 'Название новой задачи' });
    const addButton = page.getByRole('button', { name: '+ Добавить' });
    const aNewTitle = 'Первая карточка';
    const nextTitle = 'Следующая карточка';
    const addUrl = origin + '/api/add/' + encodeURIComponent(aNewTitle);
    let unblock;
    let seen;
    const held = new Promise(resolve => { unblock = resolve; });
    const reached = new Promise(resolve => { seen = resolve; });
    let count = 0;
    await page.route(addUrl, async route => {
      count++;
      seen();
      await held;
      await route.continue();
    });
    try {
      await addInput.fill(aNewTitle);
      await addInput.press('Enter');
      await reached;
      assert.equal(await addButton.isDisabled(), true);
      await addInput.fill(nextTitle);
      await addInput.press('Enter');
      if (process.env.DM_BOARD_ADD_DRAFT_SCREENSHOT) {
        await page.screenshot({path: process.env.DM_BOARD_ADD_DRAFT_SCREENSHOT, animations: 'disabled'});
      }
      const posted = page.waitForResponse(response => response.url() === addUrl);
      unblock();
      assert.equal((await posted).status(), 200);
      await page.locator('.card .title').getByText(aNewTitle, { exact: true }).waitFor();
      assert.equal(await addInput.inputValue(), nextTitle);
      assert.equal(count, 1);
    } finally {
      unblock();
      await page.unroute(addUrl);
    }
    const nextUrl = origin + '/api/add/' + encodeURIComponent(nextTitle);
    const nextPosted = page.waitForResponse(response => response.url() === nextUrl);
    await addButton.click();
    assert.equal((await nextPosted).status(), 200);
    await page.waitForFunction(() => document.getElementById('nt').value === '');
    await page.reload();
    for (const title of [aNewTitle, nextTitle]) {
      await page.locator('#todo .title').getByText(title, { exact: true }).waitFor();
      assert.equal((await readTasks()).filter(task => task.title === title && task.status === 'todo').length, 1);
    }
    // A direct move updates the real board while the user starts searching.
    // No synthetic response is supplied; hold only this one request.
    const nextRow = (await readTasks()).find(task => task.title === nextTitle);
    const moving = page.locator('[data-id="' + nextRow.id + '"]');
    const moveUrl = origin + '/api/move/' + nextRow.id + '/doing';
    let releaseMove;
    let markMove;
    const delayed = new Promise(resolve => { releaseMove = resolve; });
    const moveReached = new Promise(resolve => { markMove = resolve; });
    const boardSearch = page.getByRole('searchbox', {name: 'Поиск по названию, описанию и меткам'});
    await page.route(moveUrl, async route => {
      markMove();
      await delayed;
      await route.continue();
    });
    try {
      await moving.getByRole('button', {name: 'Переместить в Doing', exact: true}).click();
      await moveReached;
      await boardSearch.fill('Следующая');
      const received = page.waitForResponse(response => response.url() === moveUrl);
      releaseMove();
      assert.equal((await received).status(), 200);
      await page.locator('#doing [data-id="' + nextRow.id + '"]:visible').waitFor();
      assert.equal(await boardSearch.evaluate(node => document.activeElement === node), true);
      assert.equal(await boardSearch.inputValue(), 'Следующая');
    } finally {
      releaseMove();
      await page.unroute(moveUrl);
    }
    await boardSearch.press('Escape');
    await moving.getByRole('button', {name: 'Переместить в Todo', exact: true}).press('Enter');
    const movedBack = page.locator('#todo [data-id="' + nextRow.id + '"]:visible');
    await movedBack.waitFor();
    assert.equal(await movedBack.evaluate(node => document.activeElement === node), true);
    assert.deepEqual(await fs.readdir(dir), ['board.json']);
    assert.deepEqual(errors, []);
    console.log('PASS: reset restores all columns and keeps the draft and focus; metadata and Unicode tag/title filters on desktop/mobile without writes, actual failed save retains bytes, exact drag on retry, reload, checksum, edit persistence and conflict rejection; queued creation draft survives a delayed save');
  } finally {
    try {
      if (browser) await browser.close();
    } finally {
      if (proc) {
        proc.kill();
        await closed;
      }
      await fs.rm(cwd, { recursive: true, force: true });
    }
  }
}

run(process.argv[2]).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
