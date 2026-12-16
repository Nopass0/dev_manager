// Exercise optimistic card edits on an owned disposable loopback board only.
const assert = require('node:assert/strict');
const { readFile, stat } = require('node:fs/promises');
const path = require('node:path');
const { withBoard } = require('./kanban-test-board.cjs');

async function main() {
  let owned;
  await withBoard(process.env.DM_BINARY, async (url, directory) => {
    owned = directory;
    const input = (route, options) => fetch(new URL(route, url), {
      ...options, signal: AbortSignal.timeout(4000), redirect: 'error',
    });
    const load = async () => {
      const result = await input('/api/tasks');
      assert.equal(result.status, 200);
      return await result.json();
    };
    const text = ({ title, description }) => ({ title, description });
    const edit = (id, expected, replacement) => input('/api/edit/' + encodeURIComponent(id), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ expected, replacement }),
    });
    assert.deepEqual(await load(), []);
    for (const title of ['Черновик', 'Соседняя карточка']) {
      const result = await input('/api/add/' + encodeURIComponent(title), { method: 'POST' });
      assert.equal(result.status, 200);
      await result.text();
    }
    const [original, neighbor] = await load();
    const firstSnapshot = text((await load())[0]);
    const secondSnapshot = text((await load())[0]);
    const accepted = { title: 'Сохранённая правка', description: 'строка один\nстрока два' };
    const secondDraft = { title: 'Мой новый заголовок', description: secondSnapshot.description };
    const first = await edit(original.id, firstSnapshot, accepted);
    assert.equal(first.status, 200);
    await first.text();
    const storage = path.join(directory, '.dm', 'board.json');
    const afterFirst = await readFile(storage);
    const stale = await edit(original.id, secondSnapshot, secondDraft);
    assert.equal(stale.status, 409);
    await stale.text();
    assert.deepEqual(await readFile(storage), afterFirst);
    assert.deepEqual(await load(), [{ ...original, ...accepted }, neighbor]);
    const current = text((await load())[0]);
    const explicitlyMerged = { ...current, title: secondDraft.title };
    const retry = await edit(original.id, current, explicitlyMerged);
    assert.equal(retry.status, 200);
    await retry.text();
    const final = [{ ...original, ...explicitlyMerged }, neighbor];
    assert.deepEqual(await load(), final);
    const saved = await readFile(storage, 'utf8');
    const newline = saved.indexOf('\n');
    assert.match(saved.slice(0, newline), /^[0-9a-f]{32}$/);
    const persisted = JSON.parse(saved.slice(newline + 1));
    assert.deepEqual(persisted.tasks, final);
  });
  await assert.rejects(stat(owned), { code: 'ENOENT' });
  console.log('KANBAN_OWNED_EDIT_CONFLICT_EXPLICIT_RETRY_PASS');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
