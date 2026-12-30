// Owned board: corruption must not silently substitute an empty board.
const assert = require('node:assert/strict');
const { readFile, writeFile, stat } = require('node:fs/promises');
const path = require('node:path');
const { withBoardSessions } = require('./kanban-test-board.cjs');

// Match the existing on-disk checksum for intentionally malformed JSON.
// This is accidental-corruption detection, not authentication.
function envelope(json) {
  const bytes = Buffer.from(json, 'utf8');
  const fold = (seed, data) => {
    for (const byte of data) seed = BigInt.asUintN(64, (seed ^ BigInt(byte)) * 0x100000001b3n);
    return seed.toString(16).padStart(16, '0');
  };
  const checksum = fold(0xcbf29ce484222325n, bytes) +
    fold(0x84222325cbf29ce4n, [...bytes].reverse());
  return Buffer.concat([Buffer.from(checksum + '\n'), bytes]);
}

async function request(url, route, status, options = {}) {
  const response = await fetch(new URL(route, url), {
    ...options, redirect: 'error', signal: AbortSignal.timeout(4000),
  });
  assert.equal(response.status, status, route);
  return response.json();
}

async function main() {
  let owned;
  await withBoardSessions(process.env.DM_BINARY, async (start, directory) => {
    owned = directory;
    const file = path.join(directory, '.dm', 'board.json');
    let good, original;
    await start(async url => {
      for (const title of ['Первая', 'Соседняя']) {
        await request(url, '/api/add/' + encodeURIComponent(title), 200, { method: 'POST' });
      }
      original = await request(url, '/api/tasks', 200);
      good = await readFile(file);
      assert.equal(original.length, 2);
    });
    for (const broken of [
      // Incorrect checksum, still valid UTF-8/JSON.
      Buffer.concat([Buffer.from(good[0] === 0x30 ? '1' : '0'), good.subarray(1)]),
      // Invalid UTF-8 at the end of a formerly valid file.
      Buffer.concat([good, Buffer.from([0xff])]),
      // Matching checksum cannot make malformed JSON or invalid schema valid.
      envelope(''),
      envelope('  \t'),
      envelope('{"tasks":['),
      envelope('{"last_issued_id":1}'),
      envelope('{"tasks":[{"id":"t1","title":"Invalid status","status":"missing"}]}'),
      envelope('{"tasks":[],"last_issued_id":18446744073709551616}'),
    ]) {
      await writeFile(file, broken);
      await start(async url => {
        const a = original[0];
        const requests = [
          ['/api/tasks', {}],
          ['/api/add/' + encodeURIComponent('Не добавлять'), { method: 'POST' }],
          ['/api/move/' + a.id + '/doing', { method: 'POST' }],
          ['/api/delete/' + a.id, { method: 'POST' }],
          ['/api/edit/' + a.id, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              expected: { title: a.title, description: a.description },
              replacement: { title: 'Не менять', description: a.description },
            }),
          }],
        ];
        for (const [route, options] of requests) {
          assert.deepEqual(await request(url, route, 500, options), { error: 'board read failed' });
          assert.deepEqual(await readFile(file), broken);
        }
      });
      assert.deepEqual(await readFile(file), broken);
    }
    // Explicit recovery from the owned fixture, not automatic overwrite.
    await writeFile(file, good);
    await start(async url => {
      assert.deepEqual(await request(url, '/api/tasks', 200), original);
      await request(url, '/api/move/' + original[0].id + '/doing', 200, { method: 'POST' });
      const moved = await request(url, '/api/tasks', 200);
      assert.deepEqual(moved, [original[1], { ...original[0], status: 'doing' }]);
    });
    await start(async url => {
      assert.deepEqual(await request(url, '/api/tasks', 200),
        [original[1], { ...original[0], status: 'doing' }]);
    });
  });
  await assert.rejects(stat(owned), { code: 'ENOENT' });
  console.log('KANBAN_CORRUPT_STORAGE_RECOVERY_PASS');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
