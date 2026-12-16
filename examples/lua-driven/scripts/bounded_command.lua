-- Linux with GNU coreutils; run directly with dm lua, not as a service hook.
-- The command is fixed, and only the optional fixture mode comes from the environment.
local slow = dm_os.getenv("DM_LUA_SLOW") == "1"
local command = slow
    and [[timeout 1s sh -c 'printf "%s\n" "waiting" >&2; exec sleep 30']]
    or [[timeout 1s sh -c 'printf "%s\n" "ready"']]

local result = dm_os.exec(command)
if result.code == 124 then
    error("command timed out: " .. result.stderr)
end
if result.code ~= 0 then
    error("command failed (" .. result.code .. "): " .. result.stderr)
end
assert(result.stdout == "ready\n", "unexpected command output")
print(result.stdout)
