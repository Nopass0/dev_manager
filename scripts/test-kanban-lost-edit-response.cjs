// Only a disposable owned board. A lost edit response never warrants replay.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');
async function verify(origin, mode) {
  const browser = await chromium.launch({headless:true, executablePath:process.env.DM_CHROMIUM_PATH || undefined});
  try {
    const page = await browser.newPage({viewport:{width:390,height:844}});
    page.setDefaultTimeout(2500);
    const at = path => new URL(path,origin).href;
    const path = '/api/edit/t1';
    const read = async () => (await (await page.request.get(at('/api/tasks'))).json()).find(t=>t.id==='t1');
    assert.equal((await page.request.post(at('/api/add/'+encodeURIComponent('Исходная')))).status(),200);
    const original = await read();
    const expected = {title:original.title, description:original.description};
    const replacement = {title:'Новый заголовок',description:'Сохраняемый черновик'};
    const posts=[], errors=[];
    page.on('request', r=>{if(r.method()==='POST') posts.push(new URL(r.url()).pathname);});
    page.on('pageerror', e=>errors.push(e.message));
    await page.route(at(path),async route=>{
      if(mode!=='not-sent') assert.equal((await route.fetch()).status(),200);
      await route.abort('connectionreset');
    },{times:1});
    await page.goto(origin.href);
    await page.locator('[data-id=t1] .edit-card').click();
    const dialog=page.locator('#edit-dialog');
    const title=dialog.getByLabel('Название'), desc=dialog.getByLabel('Описание');
    const save=dialog.locator('#edit-submit'); const check=dialog.getByRole('button',{name:'Проверить состояние'});
    await title.fill(replacement.title); await desc.fill(replacement.description); await save.click();
    await check.waitFor();
    await page.waitForFunction(()=>document.activeElement.id==='edit-reconcile');
    assert.equal(await title.getAttribute('readonly'),'');
    assert.equal(await save.isDisabled(),true);
    assert.equal(await title.inputValue(),replacement.title);
    assert.equal(await desc.inputValue(),replacement.description);
    assert.deepEqual(posts,[path]);
    if (mode==='committed' && process.env.DM_BOARD_LOST_EDIT_SCREENSHOT) {
      await page.screenshot({path:process.env.DM_BOARD_LOST_EDIT_SCREENSHOT});
    }
    if(mode==='cancel') {
      await dialog.getByRole('button',{name:'Отмена'}).click();
      await dialog.waitFor({state:'hidden'});
      const refresh=page.getByRole('button',{name:'Обновить доску'});
      await refresh.waitFor();
      await refresh.click();
      await page.getByText('Доска обновлена.',{exact:true}).waitFor();
      assert.equal((await read()).title,replacement.title);
      assert.deepEqual(posts,[path]); assert.deepEqual(errors,[]);
      console.log('PASS: cancel; global read-only refresh; no automatic replay');
      return;
    }
    if(mode==='third') {
      const third={title:'Другая вкладка',description:'Новое описание'};
      const r=await page.request.post(at(path),{data:{expected:replacement,replacement:third}});
      assert.equal(r.status(),200);
    }
    if(mode==='committed') {
      await page.route(at('/api/tasks'),r=>r.fulfill({status:503}),{times:1});
      await check.click(); await dialog.getByText('Не удалось проверить состояние.',{exact:false}).waitFor();
      await page.waitForFunction(()=>document.activeElement.id==='edit-reconcile');
      assert.equal(await save.isDisabled(),true); assert.equal(await title.inputValue(),replacement.title);
      assert.deepEqual(posts,[path]);
    }
    await check.click();
    if(mode==='committed') {
      await dialog.waitFor({state:'hidden'}); assert.equal((await read()).title,replacement.title);
      await page.getByText('Сервер уже хранит этот текст.',{exact:true}).waitFor();
    } else if(mode==='not-sent') {
      await dialog.getByText('Сервер ещё хранит прежний текст.',{exact:false}).waitFor();
      await page.waitForFunction(()=>document.activeElement.id==='edit-submit');
      assert.equal(await title.inputValue(),replacement.title); assert.equal(await save.isEnabled(),true);
      assert.deepEqual(posts,[path]); assert.equal((await read()).title,expected.title);
      await save.click(); await dialog.waitFor({state:'hidden'}); assert.equal((await read()).title,replacement.title);
    } else {
      await dialog.getByText('Карточка изменилась в другой вкладке.',{exact:false}).waitFor();
      assert.equal(await title.inputValue(),replacement.title); assert.equal(await desc.inputValue(),replacement.description);
      await page.waitForFunction(()=>document.activeElement.id==='edit-card-title');
      assert.equal(await save.isDisabled(),true); assert.equal((await read()).title,'Другая вкладка');
    }
    assert.deepEqual(posts,mode==='not-sent'?[path,path]:[path]); assert.deepEqual(errors,[]);
    console.log('PASS: '+mode+'; read-only reconciliation; no automatic replay');
  } finally { await browser.close(); }
}
(async()=>{for(const mode of ['committed','not-sent','third','cancel']) await withBoard(process.env.DM_BINARY,origin=>verify(origin,mode));})().catch(e=>{console.error(e);process.exitCode=1});
