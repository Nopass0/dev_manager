// Exercise only disposable board processes; this check does not start Chromium.
const assert = require('node:assert/strict');
const { readFile, stat } = require('node:fs/promises');
const path = require('node:path');
const { withBoard } = require('./kanban-test-board.cjs');

async function list(url) {
  const response = await fetch(new URL('/api/tasks', url));
  assert.equal(response.status, 200);
  return await response.json();
}

async function add(url, name) {
  const response = await fetch(new URL('/api/add/' + encodeURIComponent(name), url), {
    method: 'POST',
  });
  assert.equal(response.status, 200);
}

async function main() {
  const binary = process.env.DM_BINARY;
  let first, second;
  const sentinel = new Error('disposable fixture callback rejected');
  await withBoard(binary, async (outer, outerDir) => {
    first = outerDir;
    assert.deepEqual(await list(outer), []);
    await add(outer, 'Проверка первой доски');
    const expected = await list(outer);
    assert.equal(expected.length, 1);
    const outerFile = path.join(outerDir, '.dm', 'board.json');
    const originalBytes = await readFile(outerFile);

    await assert.rejects(withBoard(binary, async (inner, innerDir) => {
      second = innerDir;
      assert.notEqual(outer.port, inner.port);
      assert.notEqual(outerDir, innerDir);
      assert.deepEqual(await list(inner), []);
      await add(inner, 'Проверка второй доски');
      const innerTasks = await list(inner);
      assert.equal(innerTasks.length, 1);
      assert.notDeepEqual(innerTasks, expected);
      assert.deepEqual(await list(outer), expected);
      assert.deepEqual(await readFile(outerFile), originalBytes);
      throw sentinel;
    }), reason => reason === sentinel);

    await assert.rejects(stat(second), { code: 'ENOENT' });
    assert.deepEqual(await list(outer), expected);
    assert.deepEqual(await readFile(outerFile), originalBytes);
  });
  await assert.rejects(stat(first), { code: 'ENOENT' });
  console.log('KANBAN_TWO_OWNED_FIXTURES_AND_FAILURE_CLEANUP_PASS');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
