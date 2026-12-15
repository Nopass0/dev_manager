# Read-only MCP starter / Пример MCP только для чтения

Use the values in [client.example.json](client.example.json) in an MCP client's
stdio configuration. Replace the workspace with this directory's absolute
path. On Windows, use e.g. `C:/Projects/dev_manager/examples/mcp-read-only`
and an explicit path to `dm.exe` if needed. No startup source-text access,
application execution or network listener is enabled.

Заполните настройки stdio-клиента по [client.example.json](client.example.json).
Укажите абсолютный путь к этому каталогу. В Windows при необходимости укажите
точный путь к `dm.exe`. Пример не включает выдачу текста исходника, запуск
приложений или сетевой сервер.

- `project.info`, `{}`: one approved source, marker metadata enabled,
  source excerpts disabled / один источник, метаданные меток включены, текст выключен.
- `code.search`, `{"query":"RELEASE_LABEL"}`: matches / совпадения
  `src/fixture.rs:1:11` and `src/fixture.rs:4:5`.
- `project.markers`, `{"id":"label"}`: range / диапазон `src/fixture.rs:3–5`.

Each stdio process keeps its own startup snapshot. Restart a server to see source edits; any still-open server keeps its previous snapshot and options.

У каждого процесса stdio свой снимок исходников на момент запуска. Чтобы увидеть правки, перезапустите сервер; уже работающий экземпляр сохранит прежний снимок и параметры.

Run / Проверка: `python scripts/test-mcp-client.py path/to/dm`.
