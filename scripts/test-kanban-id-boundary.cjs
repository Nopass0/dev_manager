// Exercise the persisted ID limit across disposable, sequential dm processes.
const assert = require('node:assert/strict');
const { mkdir, readFile, stat, writeFile } = require('node:fs/promises');
const path = require('node:path');
const { withBoardSessions } = require('./kanban-test-board.cjs');

function checksum(json) {
  const bytes = Buffer.from(json, 'utf8');
  const fold = (seed, data) => {
    for (const byte of data) seed = BigInt.asUintN(64, (seed ^ BigInt(byte)) * 0x100000001b3n);
    return seed.toString(16).padStart(16, '0');
  };
  return fold(0xcbf29ce484222325n, bytes) + fold(0x84222325cbf29ce4n, [...bytes].reverse());
}

function api(url) {
  const request = (route, options) => fetch(new URL(route, url), {
    ...options, redirect: 'error', signal: AbortSignal.timeout(4000),
  });
  return {
    async list() {
      const response = await request('/api/tasks');
      assert.equal(response.status, 200);
      return response.json();
    },
    async post(route, status, body) {
      const response = await request(route, {
        method: 'POST',
        ...(body === undefined ? {} : {
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        }),
      });
      assert.equal(response.status, status, route);
      return response.json();
    },
  };
}

async function main() {
  const last = '18446744073709551615';
  const previous = '18446744073709551614';
  const card = { id: 't1', title: 'Соседняя карточка', description: 'точные байты',
    status: 'doing', tags: ['сохранить'], priority: 2 };
  // JS Numbers cannot represent u64::MAX exactly. Seed its decimal token
  // explicitly and check the persisted token rather than a rounded JS number.
  const json = '{"tasks":[' + JSON.stringify(card) + '],"last_issued_id":' + previous + '}';
  let owned;
  let finalBytes;
  await withBoardSessions(process.env.DM_BINARY, async (start, directory) => {
    owned = directory;
    const dir = path.join(directory, '.dm');
    const file = path.join(dir, 'board.json');
    await mkdir(dir);
    await writeFile(file, checksum(json) + '\n' + json, { flag: 'wx' });
    await start(async url => {
      const board = api(url);
      assert.deepEqual(await board.list(), [card]);
      await board.post('/api/add/' + encodeURIComponent('Последняя карточка'), 200);
      const [neighbor, max] = await board.list();
      assert.deepEqual(neighbor, card);
      assert.equal(max.id, 't' + last);
      const before = await readFile(file);
      assert.match(before.toString(), /"last_issued_id":\s*18446744073709551615\s*}/);
      assert.deepEqual(await board.post('/api/add/not-created', 409), { error: 'card IDs exhausted' });
      assert.deepEqual(await readFile(file), before);
      assert.deepEqual(await board.list(), [card, max]);
      await board.post('/api/delete/' + max.id, 200);
      assert.deepEqual(await board.list(), [card]);
      finalBytes = await readFile(file);
    });
    await start(async url => {
      const board = api(url);
      assert.deepEqual(await board.list(), [card]);
      assert.deepEqual(await readFile(file), finalBytes);
      assert.deepEqual(await board.post('/api/add/not-reused', 409), { error: 'card IDs exhausted' });
      await board.post('/api/move/t' + last + '/done', 404);
      await board.post('/api/delete/t' + last, 404);
      await board.post('/api/edit/t' + last, 404, {
        expected: { title: 'Последняя карточка', description: '' },
        replacement: { title: 'Нельзя менять соседа', description: '' },
      });
      assert.deepEqual(await board.list(), [card]);
      assert.deepEqual(await readFile(file), finalBytes);
      assert.match(finalBytes.toString(), /"last_issued_id":\s*18446744073709551615\s*}/);
      const storage = finalBytes.toString();
      const split = storage.indexOf('\n');
      assert.equal(storage.slice(0, split), checksum(storage.slice(split + 1)));
    });
  });
  await assert.rejects(stat(owned), { code: 'ENOENT' });
  console.log('KANBAN_EXHAUSTED_ID_RESTART_PASS');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
