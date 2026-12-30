const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');
async function verify(url) {
  const browser=await chromium.launch({headless:true,executablePath:process.env.DM_CHROMIUM_PATH});
  try {
    const page=await browser.newPage({viewport:{width:390,height:844}});
    const writes=[], errors=[];
    page.on('request', r=>{if(r.method()==='POST') writes.push(decodeURIComponent(new URL(r.url()).pathname));});
    page.on('pageerror', e=>errors.push(e.message));
    await page.goto(url.href);
    const input=page.locator('#nt');
    await page.waitForFunction(()=>!document.querySelector('#board-add-submit').disabled);
    const keyEvents=await input.evaluateHandle(el=>{
      const log=[];
      el.addEventListener('keydown', e=>log.push([e.key,e.isComposing]));
      return log;
    });
    await input.focus();
    const cdp=await page.context().newCDPSession(page);
    await cdp.send('Input.imeSetComposition',{text:'日本の予定',selectionStart:5,selectionEnd:5});
    assert.equal(await input.inputValue(),'日本の予定');
    await input.press('Enter');
    assert.ok((await keyEvents.jsonValue()).some(([key,composing])=>key==='Enter'&&composing));
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert.deepEqual(writes,[],'The IME confirmation must not submit the add form');
    assert.deepEqual(await (await page.request.get(new URL('/api/tasks',url).href)).json(),[]);
    await cdp.send('Input.insertText',{text:'日本の予定'});
    assert.equal(await input.inputValue(),'日本の予定');
    await input.press('Enter');
    await page.getByText('日本の予定',{exact:true}).waitFor();
    assert.deepEqual(writes,['/api/add/日本の予定']);
    const stored=await (await page.request.get(new URL('/api/tasks',url).href)).json();
    assert.deepEqual(stored.map(x=>x.title),['日本の予定']);
    await page.reload();
    await page.getByText('日本の予定',{exact:true}).waitFor();
    assert.deepEqual(errors, []);
    if (process.env.DM_BOARD_IME_SCREENSHOT) await page.screenshot({path: process.env.DM_BOARD_IME_SCREENSHOT});
    console.log('KANBAN_IME_ADD_NATIVE_PASS');
  } finally { await browser.close(); }
}
withBoard(process.env.DM_BINARY,verify).catch(e=>{console.error(e);process.exitCode=1;});
