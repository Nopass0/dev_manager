// Check one temporary board across two independent, sequential dm processes.
const assert = require('node:assert/strict');
const { readFile, stat } = require('node:fs/promises');
const path = require('node:path');
const { withBoardSessions } = require('./kanban-test-board.cjs');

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
    async add(title) {
      const response = await request('/api/add/' + encodeURIComponent(title), { method: 'POST' });
      assert.equal(response.status, 200);
      await response.text();
    },
    async move(id, column, before, status) {
      const parts = [id, column, before].filter(value => value !== undefined);
      const response = await request('/api/move/' + parts.map(encodeURIComponent).join('/'), {
        method: 'POST',
      });
      assert.equal(response.status, status);
      await response.text();
    },
    async edit(id, expected, replacement, status) {
      const response = await request('/api/edit/' + encodeURIComponent(id), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ expected, replacement }),
      });
      assert.equal(response.status, status);
      await response.text();
    },
  };
}

const editFields = ({ title, description }) => ({ title, description });

async function main() {
  let owned;
  let before;
  const persistedEdit = { title: 'После перезапуска', description: 'строка один\nстрока два' };
  await withBoardSessions(process.env.DM_BINARY, async (start, directory) => {
    owned = directory;
    const file = path.join(directory, '.dm', 'board.json');
    let card, anchor, neighbor, stale, saved;
    await start(async url => {
      const board = api(url);
      assert.deepEqual(await board.list(), []);
      await board.add('Первая карточка');
      await board.add('Якорь в целевой колонке');
      await board.add('Соседняя карточка');
      [card, anchor, neighbor] = await board.list();
      assert.notEqual(card.id, neighbor.id);
      stale = editFields(card);
      await board.edit(card.id, stale, persistedEdit, 200);
      await board.move(anchor.id, 'doing', undefined, 200);
      await board.move(card.id, 'doing', anchor.id, 200);
      card = { ...card, status: 'doing' };
      anchor = { ...anchor, status: 'doing' };
      assert.deepEqual(await board.list(), [neighbor, { ...card, ...persistedEdit }, anchor]);
      saved = await readFile(file);
    });
    assert.deepEqual(await readFile(file), saved);
    await start(async url => {
      const board = api(url);
      before = await board.list();
      assert.deepEqual(before, [neighbor, { ...card, ...persistedEdit }, anchor]);
      assert.deepEqual(await readFile(file), saved);
      // A stale anchor exists but is not in the requested destination.
      await board.move(neighbor.id, 'done', anchor.id, 409);
      assert.deepEqual(await readFile(file), saved);
      assert.deepEqual(await board.list(), before);
      const title = 'Исправленный заголовок';
      await board.edit(card.id, stale, { ...stale, title }, 409);
      assert.deepEqual(await readFile(file), saved);
      assert.deepEqual(await board.list(), before);
      const current = editFields((await board.list()).find(task => task.id === card.id));
      await board.edit(card.id, current, { ...current, title }, 200);
      const final = [neighbor, { ...card, ...persistedEdit, title }, anchor];
      assert.deepEqual(await board.list(), final);
      const storage = await readFile(file, 'utf8');
      const separator = storage.indexOf('\n');
      assert.match(storage.slice(0, separator), /^[0-9a-f]{32}$/);
      assert.deepEqual(JSON.parse(storage.slice(separator + 1)).tasks, final);
    });
  });
  await assert.rejects(stat(owned), { code: 'ENOENT' });
  console.log('KANBAN_RESTART_ORDER_AND_STALE_REQUESTS_PASS');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
