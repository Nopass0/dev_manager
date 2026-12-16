# Example: Lua-Driven Development

This project demonstrates using **Lua scripts for everything** — build validation,
smoke tests, integration tests, and health monitoring.

## Quick Start

```sh
cd examples/lua-driven

# Create the API service from template:
dm init --template=bun-elysia --name=api
cd api && mv ../api/* . 2>/dev/null || true
cd ..

# Install deps and start:
dm setup
dm start  # smoke tests run automatically after startup

# Run integration tests:
dmx test          # or: dm lua scripts/integration_test.lua

# Start health monitor (in another terminal):
dmx monitor       # or: dm lua scripts/monitor.lua
```

## Standalone timeout check (Linux)

From this example directory, run the following without Bun or any service:

\`\`\`sh
dm lua scripts/bounded_command.lua
DM_LUA_SLOW=1 dm lua scripts/bounded_command.lua
\`\`\`

The first invocation prints `ready`; the second intentionally fails after
about one second. GNU `timeout` bounds the child, not the Lua script.
The script turns the child status of 124 and captured stderr into a CLI failure.
This fixture is not a service hook or a Windows command.

## How It Works

The `dm.yaml` configures Lua hooks:

```yaml
services:
  api:
    hooks:
      after_start: [scripts/smoke.lua]      # Runs after health check passes
      after_build: [scripts/check_artifacts.lua]  # Runs after build
      check_deps: true                       # Auto-installs dependencies
```

## Scripts

| Script | Trigger | What it does |
|---|---|---|
| `smoke.lua` | auto (after_start) | Waits for health, verifies endpoint, checks process & memory |
| `check_artifacts.lua` | auto (after_build) | Validates dist/ has files, warns on large artifacts |
| `integration_test.lua` | manual (`dmx test`) | 10 tests: HTTP, process, memory, config, JSON, fs, regex |
| `monitor.lua` | manual (`dmx monitor`) | Continuous health check, auto-restart on failures |

## What the Scripts Use

```lua
-- HTTP requests
http.get("http://localhost:3000/health")

-- Interactive child process (stdout only; stderr is discarded)
-- p.read_all() waits for stdout EOF with no built-in timeout.
-- Use a finite text-producing child and check p.wait() for its exit code.

-- Process management
proc.find("bun")           -- find PIDs
proc.rss(pid)              -- memory usage
proc.kill(pid)             -- kill process

-- Service management
svc.restart("api")          -- restart service
svc.start("api")

-- Project context
dm_ctx.services()           -- list services
dm_ctx.service("api")       -- get service config

-- Files
fs.write("/tmp/test", "data")
fs.read("/tmp/test")        -- UTF-8 text, or nil when unreadable
-- Use fs.copy(source, destination) to preserve binary bytes.
fs.exists("dist")

-- OS
-- Run a finite trusted shell command in dm's current directory and environment.
-- exec returns code, stdout and stderr separately; check code explicitly.
-- It has no built-in timeout and returns text, not exact binary bytes.
dm_os.exec("ls")
dm_os.sleep(5000)           -- wait 5s

-- JSON
json.encode({name = "test"})
json.decode('{"x": 1}')

-- Regex
regex.match("%d+", "abc123")  -- "123"

-- System info
sys.os       -- "windows" / "linux"
sys.homedir  -- home directory
path.join({"a", "b"})  -- join paths

-- Logging
log.info("message")
dm_log.warn("warning")
```

## Writing Your Own Tests

Create a Lua file and use the `test()` helper pattern:

```lua
-- my_test.lua
local passed = 0

local function test(name, fn)
    local ok, err = pcall(fn)
    if ok then
        passed = passed + 1
        log.info("  ✓ " .. name)
    else
        error(name .. " failed: " .. tostring(err))
    end
end

test("something works", function()
    assert(1 + 1 == 2)
end)

log.info("All " .. passed .. " tests passed")
```

Run it:
```sh
dm lua my_test.lua
```
