// Compare two explicitly selected dm executables on fresh, disposable local boards.
const assert = require('node:assert/strict');
const { mkdir, readFile, writeFile } = require('node:fs/promises');
const { join } = require('node:path');
const { chromium } = require('playwright');
const { withBoard } = require('./kanban-test-board.cjs');

const statuses = ['todo', 'doing', 'done'];
const moveTitle = 'Move this fixture card';

function checksum(text) {
  const fold = (seed, bytes) => {
    for (const byte of bytes) seed = BigInt.asUintN(64, (seed ^ BigInt(byte)) * 0x100000001b3n);
    return seed.toString(16).padStart(16, '0');
  };
  const bytes = Buffer.from(text, 'utf8');
  return fold(0xcbf29ce484222325n, bytes) + fold(0x84222325cbf29ce4n, bytes.reverse());
}

async function sample(browser, executable, size, kind, shot) {
  return withBoard(executable, async (origin, cwd) => {
    const tasks = Array.from({ length: size }, (_, i) => ({
      id: 't' + (i + 1), title: i === 0 ? moveTitle : 'Card ' + (i + 1),
      description: '', status: statuses[i % statuses.length], tags: [], priority: 0,
    }));
    const dir = join(cwd, '.dm');
    const store = join(dir, 'board.json');
    const json = JSON.stringify({ tasks }, null, 2);
    const initial = checksum(json) + '\n' + json;
    await mkdir(dir, { recursive: true });
    await writeFile(store, initial, { flag: 'wx' });

    const context = await browser.newContext({ viewport: { width: 1200, height: 800 }, reducedMotion: 'reduce' });
    try {
      await context.route('**/*', route => {
        return new URL(route.request().url()).origin === origin.origin ? route.continue() : route.abort();
      });
      const page = await context.newPage();
      const errors = [], posts = [];
      page.on('pageerror', e => errors.push(e.message));
      page.on('request', r => {
        if (r.method() === 'POST') posts.push(new URL(r.url()).pathname);
      });
      await page.addInitScript(({ title, expected }) => {
        window.boardBench = {};
        const marks = window.boardBench;
        const plainFetch = window.fetch.bind(window);
        window.fetch = function (input, init) {
          const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
          const called = performance.now();
          const response = plainFetch(input, init);
          if (marks.clickStart === undefined || marks.moveVisible !== undefined) return response;
          if (path === '/api/move/t1/doing') {
            marks.moveStart = called;
            return response.then(value => {
              marks.moveHeaders = performance.now();
              return value;
            });
          }
          if (path === '/api/tasks' && marks.moveHeaders !== undefined) {
            marks.refreshStart = called;
            return response.then(value => {
              const read = value.json.bind(value);
              value.json = function () {
                return read().then(tasks => {
                  marks.refreshDecoded = performance.now();
                  return tasks;
                });
              };
              return value;
            });
          }
          return response;
        };
        document.addEventListener('click', event => {
          const card = event.target.closest('.card');
          const button = event.target.closest('button');
          if (card?.querySelector('.title')?.textContent === title && button?.textContent.includes('Doing')) {
            marks.clickStart = performance.now();
          }
        }, true);
        new MutationObserver(() => {
          if (marks.ready === undefined && document.querySelectorAll('.card').length === expected) {
            marks.ready = performance.now();
          }
          if (marks.clickStart !== undefined && marks.moveVisible === undefined
            && [...document.querySelectorAll('#doing .title')].some(node => node.textContent === title)
            && document.querySelectorAll('.card').length === expected) {
            marks.moveVisible = performance.now() - marks.clickStart;
          }
        }).observe(document, { childList: true, subtree: true });
      }, { title: moveTitle, expected: size });
      const read = async () => {
        const r = await page.request.get(new URL('/api/tasks', origin).href);
        assert.equal(r.status(), 200);
        return r.json();
      };

      await page.goto(origin.href);
      await page.waitForFunction(() => Number.isFinite(window.boardBench.ready));
      const ready = await page.evaluate(() => window.boardBench.ready);
      assert.deepEqual(await read(), tasks);
      assert.equal(await readFile(store, 'utf8'), initial, 'initial render must not rewrite the fixture');
      const card = page.locator('#todo .card').filter({ hasText: moveTitle });
      await card.locator('.actions button').filter({ hasText: 'Doing' }).click();
      await page.waitForFunction(() => Number.isFinite(window.boardBench.moveVisible));
      const timing = await page.evaluate(() => {
        const { clickStart, moveVisible, moveStart, moveHeaders, refreshStart, refreshDecoded } = window.boardBench;
        return {
          moveVisible,
          clickToMoveRequest: moveStart - clickStart,
          moveHeaders: moveHeaders - moveStart,
          beforeRefresh: refreshStart - moveHeaders,
          refreshAndDecode: refreshDecoded - refreshStart,
          decodedToVisible: clickStart + moveVisible - refreshDecoded,
        };
      });
      const { moveVisible, ...phases } = timing;
      assert.ok(Object.values(phases).every(value => Number.isFinite(value) && value >= 0));
      assert.ok(Math.abs(Object.values(phases).reduce((a, b) => a + b, 0) - moveVisible) < 0.1);
      assert.deepEqual(posts, ['/api/move/t1/doing']);
      const result = await read();
      const moved = { ...tasks[0], status: 'doing' };
      assert.deepEqual(result.find(t => t.id === moved.id), moved);
      assert.deepEqual(result.filter(t => t.id !== moved.id), tasks.slice(1));
      const destination = await page.locator('#doing .title').allTextContents();
      const destinationIndex = destination.indexOf(moveTitle);
      assert.ok(destinationIndex >= 0);
      if (kind === 'updated') assert.equal(destinationIndex, destination.length - 1);
      const saved = await readFile(store, 'utf8');
      await page.reload();
      await page.waitForFunction(() => Number.isFinite(window.boardBench.ready));
      assert.deepEqual(await page.locator('#doing .title').allTextContents(), destination);
      assert.deepEqual(await read(), result);
      assert.equal(await readFile(store, 'utf8'), saved);
      assert.deepEqual(posts, ['/api/move/t1/doing']);
      assert.deepEqual(errors, []);
      if (shot) await page.screenshot({ path: shot });
      return { ready, moveVisible, destinationIndex, phases };
    } finally {
      await context.close();
    }
  });
}

function distribution(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  const median = sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
  return [sorted[0], median, sorted.at(-1)].map(v => Math.round(v * 10) / 10);
}

async function main() {
  const binaries = { baseline: process.env.DM_BASELINE_BINARY, updated: process.env.DM_BINARY };
  assert.ok(binaries.baseline && binaries.updated, 'Select both exact dm binaries');
  const browser = await chromium.launch({ headless: true, executablePath: process.env.DM_CHROMIUM_PATH || undefined });
  try {
    console.log(JSON.stringify({ chromium: browser.version(), unit: 'ms', stats: 'min/median/max', repetitions: 6 }));
    for (const size of [120, 600]) {
      const samples = { baseline: [], updated: [] };
      for (let pair = -1; pair < 6; pair++) {
        for (const kind of pair % 2 === 0 ? ['baseline', 'updated'] : ['updated', 'baseline']) {
          const shot = pair === 0 && size === 120 && process.env.DM_BOARD_BENCH_FRAMES
            ? join(process.env.DM_BOARD_BENCH_FRAMES, kind + '.png') : undefined;
          const result = await sample(browser, binaries[kind], size, kind, shot);
          if (pair >= 0) samples[kind].push(result);
        }
      }
      for (const [kind, results] of Object.entries(samples)) {
        console.log(JSON.stringify({
          size, kind, ready: distribution(results.map(r => r.ready)),
          moveVisible: distribution(results.map(r => r.moveVisible)),
          phases: Object.fromEntries(Object.keys(results[0].phases).map(key =>
            [key, distribution(results.map(r => r.phases[key]))])), samples: results,
        }));
      }
    }
    console.log('PASS: exact board contents, one move, placement, and no writes on reload in both versions');
  } finally {
    await browser.close();
  }
}

main().catch(e => { console.error(e); process.exitCode = 1; });
