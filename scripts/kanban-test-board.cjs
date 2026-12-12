// Own the entire board process; a loopback URL alone does not prove isolation.
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtemp, realpath, rm } = require('node:fs/promises');
const net = require('node:net');
const { tmpdir } = require('node:os');
const path = require('node:path');
const readline = require('node:readline');

function reservePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen({ host: '127.0.0.1', port: 0, exclusive: true }, () => {
      const { port } = server.address();
      server.close(error => error ? reject(error) : resolve(port));
    });
  });
}

async function withBoard(binary, run) {
  assert.ok(binary, 'Pass a tested dm executable via DM_BINARY');
  const executable = await realpath(binary);
  const cwd = await mkdtemp(path.join(tmpdir(), 'dm-kanban-proof-'));
  let child;
  let stopped;
  try {
    const port = await reservePort();
    const env = Object.fromEntries(['PATH', 'Path', 'SystemRoot', 'WINDIR', 'LD_LIBRARY_PATH']
      .filter(key => process.env[key] !== undefined).map(key => [key, process.env[key]]));
    Object.assign(env, { HOME: cwd, USERPROFILE: cwd, TMPDIR: cwd, TEMP: cwd, TMP: cwd });
    child = spawn(executable, ['board', String(port)], { cwd, env, stdio: ['ignore', 'ignore', 'pipe'] });
    stopped = new Promise(resolve => child.once('close', resolve));
    const stderr = readline.createInterface({ input: child.stderr });
    let timer;
    try {
      await Promise.race([
        new Promise((resolve, reject) => {
          child.once('error', reject);
          child.once('close', code => reject(new Error(`test board exited before listening (${code})`)));
          stderr.on('line', line => {
            // This stderr banner is emitted AFTER successful bind in board::serve.
            if (line.startsWith(`Kanban-доска: http://localhost:${port}  (`)) resolve();
          });
        }),
        new Promise((_, reject) => {
          timer = setTimeout(() => reject(new Error('test board did not bind its own port')), 5000);
        }),
      ]);
      return await run(new URL(`http://127.0.0.1:${port}/`), cwd);
    } finally {
      clearTimeout(timer);
      stderr.close();
    }
  } finally {
    if (child) {
      if (child.exitCode === null && child.signalCode === null) child.kill();
      await stopped;
    }
    await rm(cwd, { recursive: true, force: true });
  }
}

module.exports = { withBoard };
