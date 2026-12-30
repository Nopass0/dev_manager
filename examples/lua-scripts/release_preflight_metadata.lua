-- Offline metadata-only example. Run from the Dev Manager checkout root.
-- Confirm `python --version`, place the saved release.json and manifest.json
-- in that directory, and set --current to your actual stable version.
-- No downloads, signatures, installation, upgrades, or project updates occur.
-- Keep this command literal: never put untrusted release fields into a shell.
local result = dm_os.exec("python -B scripts/release_update_plan.py --release release.json --manifest manifest.json --current 1.0.0 --target x86_64-pc-windows-msvc")
if result.code ~= 0 then
    error("Offline release preflight failed (exit " .. tostring(result.code) .. "): " .. result.stderr, 0)
end
io.write("RELEASE_PREFLIGHT_RESULT " .. result.stdout)
