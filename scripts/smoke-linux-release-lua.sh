#!/bin/bash
set -euo pipefail
if [[ $# -ne 1 || ! -x ${1:-} ]]; then
    echo "usage: $0 <built dm binary>" >&2
    exit 2
fi
fixtures=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
bin=$(realpath "$1"); tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
tmp=$(pwd -P)
cat > probe.sh <<'EOF'
#!/bin/sh
[ "$#" = 1 ] && [ "$1" = 'words with spaces' ] || exit 91
[ "${DOT_DM_CHECK:-}" = 'ephemeral value' ] || exit 92
[ "$(pwd -P)" = "${DOT_DM_CWD:-}" ] || exit 93
printf 'stdout-marker: привет'
printf 'stderr-marker: проверка' >&2
exit 7
EOF
cat > verify.lua <<'EOF'
local ok = dm_os.exec("sh ./probe.sh 'words with spaces'")
assert(ok.code == 7)
assert(ok.stdout == "stdout-marker: привет")
assert(ok.stderr == "stderr-marker: проверка")
assert(dm_os.cwd() == dm_os.getenv("DOT_DM_CWD"))
log.info("LUA_EXACT_PASS")
EOF
export DOT_DM_CWD="$tmp" DOT_DM_CHECK='ephemeral value'
"$bin" lua verify.lua > out 2>err
grep -q LUA_EXACT_PASS out
cat > bulk-probe.sh <<'EOF'
#!/bin/sh
# Each stream exceeds a conventional pipe buffer before the child exits.
LC_ALL=C awk 'BEGIN { for (i = 0; i < 70001; i++) printf "o" }'
printf ':stdout: ёж\n'
LC_ALL=C awk 'BEGIN { for (i = 0; i < 70003; i++) printf "e" }' >&2
printf ':stderr: проверка\n' >&2
exit 19
EOF
cat > bulk.lua <<'EOF'
local child = dm_os.exec("sh ./bulk-probe.sh")
assert(child.code == 19)
assert(child.stdout == string.rep("o", 70001) .. ":stdout: ёж\n")
assert(child.stderr == string.rep("e", 70003) .. ":stderr: проверка\n")
log.info("LUA_PIPE_CAPTURE_PASS")
EOF
timeout 15 "$bin" lua bulk.lua >out 2>err
grep -q LUA_PIPE_CAPTURE_PASS out
# A caller's input must not be consumed by the child launched by exec.
printf '%s' 'caller input sentinel' > caller-input
test "$(cat <caller-input)" = 'caller input sentinel'
cat > stdin.lua <<'EOF'
local child = dm_os.exec("cat")
assert(child.code == 0 and child.stdout == "" and child.stderr == "")
log.info("LUA_STDIN_EOF_PASS")
EOF
timeout 15 "$bin" lua stdin.lua <caller-input >out 2>err
grep -q LUA_STDIN_EOF_PASS out
# The 80-byte preview ends inside a multibyte character; execution must
# still see the whole inline script and write its exact UTF-8 payload.
inline="$(printf '%s' 'fs.write("inline-proof", "'; printf 'x%.0s' {1..53}; printf '%s' 'ёж🙂")')"
"$bin" lua -e "$inline" >out 2>err
test "$(cat inline-proof)" = "$(printf 'x%.0s' {1..53})ёж🙂"
printf '%s\n' 'fs.write("named-proof", "файл с пробелом")' > 'пример скрипта.lua'
"$bin" lua 'пример скрипта.lua' >out 2>err
test "$(cat named-proof)" = 'файл с пробелом'
# An absolute script path does not change the caller's working directory.
mkdir 'рабочая папка' 'папка скриптов' 'другая папка'
script="$tmp/папка скриптов/проверка пути.lua"
cat > "$script" <<'LUA'
assert(dm_os.cwd() == dm_os.getenv("DOT_DM_EXPECTED_RUNDIR"), "cwd mismatch")
local child = dm_os.exec([[pwd -P && printf '%s' "точные байты"]])
assert(child.code == 0 and child.stderr == "")
assert(child.stdout == dm_os.cwd() .. "\nточные байты")
fs.write("результат Lua.txt", "written relative to invocation")
log.info("LUA_CYRILLIC_CWD_PASS")
LUA
(
    cd "$tmp/рабочая папка"
    DOT_DM_EXPECTED_RUNDIR="$(pwd -P)" timeout 15 "$bin" lua "$script" >out 2>err
    grep -Fq LUA_CYRILLIC_CWD_PASS out
    test "$(cat 'результат Lua.txt')" = 'written relative to invocation'
)
test ! -e "$tmp/папка скриптов/результат Lua.txt"
(
    cd "$tmp/другая папка"
    code=0
    DOT_DM_EXPECTED_RUNDIR="$tmp/рабочая папка" timeout 15 "$bin" lua "$script" >out 2>err || code=$?
    test "$code" = 1
    grep -Fq 'cwd mismatch' err
    test ! -e 'результат Lua.txt'
)
cat > env-update.lua <<'EOF'
assert(dm_os.getenv("DOT_DM_SCOPE") == "original fixture")
dm_os.setenv("DOT_DM_SCOPE", "changed in Lua")
assert(dm_os.getenv("DOT_DM_SCOPE") == "changed in Lua")
local child = dm_os.exec([[printf '%s' "$DOT_DM_SCOPE"]])
assert(child.code == 0 and child.stdout == "changed in Lua" and child.stderr == "")
log.info("LUA_ENV_UPDATE_PASS")
EOF
cat > env-original.lua <<'EOF'
assert(dm_os.getenv("DOT_DM_SCOPE") == "original fixture")
log.info("LUA_ENV_ISOLATION_PASS")
EOF
export DOT_DM_SCOPE='original fixture'
"$bin" lua env-update.lua >out 2>err
grep -q LUA_ENV_UPDATE_PASS out
"$bin" lua env-original.lua >out 2>err
grep -q LUA_ENV_ISOLATION_PASS out
cat > negative.lua <<'EOF'
local command = "sh ./probe.sh 'words with spaces'"
if dm_os.getenv("DOT_DM_EXPECT") == "91" then command = "sh ./probe.sh wrong" end
local child = dm_os.exec(command)
assert(child.code == tonumber(dm_os.getenv("DOT_DM_EXPECT")))
assert(child.stdout == "" and child.stderr == "")
log.info("LUA_NEGATIVE_PASS")
EOF
DOT_DM_EXPECT=91 "$bin" lua negative.lua >out 2>err
grep -q LUA_NEGATIVE_PASS out
DOT_DM_EXPECT=92 DOT_DM_CHECK=wrong "$bin" lua negative.lua >out 2>err
grep -q LUA_NEGATIVE_PASS out
mkdir other
DOT_DM_EXPECT=93 DOT_DM_CWD="$tmp/other" "$bin" lua negative.lua >out 2>err
grep -q LUA_NEGATIVE_PASS out
printf 'not valid Lua !!!\n' > syntax.lua
if "$bin" lua syntax.lua > out 2>err; then exit 1; fi
test -s err
printf 'error("DOT_RUNTIME_MARKER")\n' > runtime.lua
if "$bin" lua runtime.lua > out 2>err; then exit 1; fi
grep -q DOT_RUNTIME_MARKER err
if "$bin" lua does-not-exist.lua > out 2>err; then exit 1; fi
printf 'fs.write("dry-wrote", "not allowed in dry-run")\n' > dry.lua
"$bin" lua dry.lua --dry-run >out 2>err
test ! -e dry-wrote
printf 'dm_os.sleep(15000)\n' > slow.lua
set +e; timeout 1 "$bin" lua slow.lua >out 2>err; code=$?; set -e
test "$code" = 124
python3 -B "$fixtures/smoke-lua-proc-io.py" "$bin"
echo DEV_UPDATE_LUA_SMOKE_PASS
