#!/bin/bash
set -euo pipefail
if [[ $# -ne 1 || ! -x ${1:-} ]]; then
    echo "usage: $0 <built dm binary>" >&2
    exit 2
fi
bin=$(realpath "$1"); tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
cat > probe.sh <<'EOF'
#!/bin/sh
test "$#" = 1
test "$1" = 'words with spaces'
test "$DOT_DM_CHECK" = 'ephemeral value'
test "$(pwd)" = "$DOT_DM_CWD"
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
echo DEV_UPDATE_LUA_SMOKE_PASS
