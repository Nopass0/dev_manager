// A native IME confirmation in the edit title must not save the form.
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const {withBoard} = require('./kanban-test-board.cjs');

async function verify(origin) {
  const browser = await chromium.launch({headless: true, executablePath: process.env.DM_CHROMIUM_PATH});
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const api = p => new URL(p, origin).href;
    assert.equal((await page.request.post(api('/api/add/Original'))).status(), 200);
    const tasks = async () => (await page.request.get(api('/api/tasks'))).json();
    const initial = await tasks();
    const writes = [], errors = [];
    page.on('request', req => {
      if (req.method() === 'POST') writes.push(new URL(req.url()).pathname);
    });
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(origin.href);
    await page.locator('.edit-card').press('Enter');
    const dialog = page.locator('#edit-dialog');
    const title = page.locator('#edit-card-title');
    await dialog.waitFor();
    await title.focus();
    await title.press('Control+a');
    const keyEvents = await title.evaluateHandle(element => {
      const log = [];
      element.addEventListener('keydown', e => log.push([e.key, e.isComposing]));
      return log;
    });
    const cdp = await page.context().newCDPSession(page);
    await cdp.send('Input.imeSetComposition', {text: '日本の予定', selectionStart: 5, selectionEnd: 5});
    assert.equal(await title.inputValue(), '日本の予定');
    await title.press('Enter');
    assert.ok((await keyEvents.jsonValue()).some(([key, composing]) => key === 'Enter' && composing));
    await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))));
    assert.deepEqual(writes, [], 'IME confirmation triggered a save');
    assert.deepEqual(await tasks(), initial);
    assert.ok(await dialog.isVisible());
    await cdp.send('Input.insertText', {text: '日本の予定'});
    assert.equal(await title.inputValue(), '日本の予定');
    await title.press('Enter');
    await dialog.waitFor({state: 'hidden'});
    assert.deepEqual(writes, ['/api/edit/' + encodeURIComponent(initial[0].id)]);
    await page.reload();
    await page.getByText('日本の予定', {exact: true}).waitFor();
    assert.deepEqual(await tasks(), [{...initial[0], title: '日本の予定'}]);
    assert.deepEqual(errors, []);
    console.log('KANBAN_EDIT_TITLE_IME_PASS');
  } finally {
    await browser.close();
  }
}

withBoard(process.env.DM_BINARY, verify).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
