<!-- Generated from the canonical repository documentation; edit the source, not this copy. -->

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

## Optional excerpt / Необязательное чтение фрагмента

Keep the default connection for metadata-only use. To read just the trusted
fixture, make a separate connection using the same configuration with
`--allow-source-read` added. First check that
`access.sourceExcerpts` in the `project.info` reply is true. Use the marker's exact `path`,
`line` and inclusive `endLine` as `path`, `start` and
`count = endLine - line + 1` in [the example request](excerpt.example.json).
It returns lines 3–5 of the fixture. Do not add this flag to clients or
sessions that should get metadata only.

Для доступа только к метаданным оставьте первую конфигурацию. Чтобы прочитать
фрагмент доверенного примера, запустите отдельное подключение с теми же
аргументами и добавьте `--allow-source-read`. Проверьте, что в ответе
`project.info` поле `access.sourceExcerpts` равно `true`. Возьмите точный
`path` метки, начальную строку `line` и включённую конечную `endLine`; параметры
запроса: `path`, `start = line`, `count = endLine - line + 1`.
[Готовый запрос](excerpt.example.json) возвращает строки 3–5. Если текст
исходников получать не нужно, не включайте эту опцию.

Each stdio process keeps its own startup snapshot. Restart a server to see source edits; any still-open server keeps its previous snapshot and options.

У каждого процесса stdio свой снимок исходников на момент запуска. Чтобы увидеть правки, перезапустите сервер; уже работающий экземпляр сохранит прежний снимок и параметры.

Repository test / Тест в checkout Dev Manager: `python scripts/test-mcp-client.py path/to/dm`.

To discover exact file IDs in the startup snapshot, call `project.info` with
`{"sourceOffset":0}`. This example returns one ID, `src/fixture.rs`, and a null
`nextOffset`; default `project.info` calls still omit that list.

Чтобы получить точные ID файлов снимка, вызовите `project.info` с
`{"sourceOffset":0}`. В примере вернётся один ID `src/fixture.rs` и null
в `nextOffset`; без аргументов список по-прежнему не выдаётся.
