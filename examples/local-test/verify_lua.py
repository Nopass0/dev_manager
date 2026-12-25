"""Run harmless Lua syntax, cwd, environment and result checks through dm."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def verify_lua(dm):
    dm = dm.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix='dm-lua-local-') as tmp:
        cwd = Path(tmp) / 'fixture с пробелом'
        cwd.mkdir()
        source = cwd / 'проверка.lua'
        fixture = cwd / 'fixture.txt'
        output = cwd / 'result.txt'
        fixture.write_bytes('проверка\r\n'.encode())
        source.write_bytes('''assert(dm_os.getenv('DM_LUA_FIXTURE') == 'факт')
assert(fs.read('fixture.txt') == 'проверка\\r\\n')
assert(not fs.exists('result.txt'))
fs.write('result.txt', 'точно\\r\\n')
log.info('DM_LUA_LOCAL_PASS')
'''.encode())
        original = source.read_bytes(), fixture.read_bytes()
        env = {key: val for key, val in os.environ.items() if not key.upper().startswith('DM_')}
        env.update(DM_LUA_FIXTURE='факт', HOME=tmp, USERPROFILE=tmp, NO_COLOR='1')

        def run(*args):
            return subprocess.run([str(dm), '--lang', 'ru', 'lua', *args], cwd=cwd,
                                  env=env, capture_output=True, timeout=15)

        dry = run('--dry-run', source.name)
        assert dry.returncode == 0 and b'syntax OK' in dry.stdout, dry
        assert not output.exists(), 'dry run executed fs.write'
        invalid = run('--dry-run', '-e', 'local x =')
        assert invalid.returncode != 0 and b'syntax error' in invalid.stdout + invalid.stderr, invalid
        assert not output.exists(), 'invalid run created a file'
        real = run(source.name)
        assert real.returncode == 0 and b'DM_LUA_LOCAL_PASS' in real.stdout, real
        assert output.read_bytes() == 'точно\r\n'.encode()
        error = run('-e', "error('DM_LUA_EXPECTED_FAILURE')")
        assert error.returncode != 0 and b'DM_LUA_EXPECTED_FAILURE' in error.stderr, error
        assert output.read_bytes() == 'точно\r\n'.encode()
        assert original == (source.read_bytes(), fixture.read_bytes())
        print('DM_LUA_LOCAL_DRY_RUN_CWD_BYTES_PASS')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dm', type=Path, help='path to compiled dm or dm.exe')
    verify_lua(parser.parse_args().dm)
