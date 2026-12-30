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

## First request in Codex / Первый запрос в Codex

After the owner has made the copied `dev-manager` skill available and configured
the starter's local stdio server, start a new Codex session in the trusted project.
Use the actual absolute executable and workspace paths (including spaces);
if the MCP client exposes a server working directory, set it to the starter
directory itself. Explicitly select the skill rather than relying on discovery:

```text
Use $dev-manager to check the connected starter project's scope, find the
marker with ID label, and report only its relative source path and line range.
Do not read source text, edit files, or execute project commands.
```

Expected result: `src/fixture.rs:3–5`. If the skill or server is unavailable,
report that separately; do not fall back to a wider source list, a shell
search, or an automatic installation. Copying a skill and configuring the
server are separate steps; the Python MCP test does not verify a live Codex
session. See [explicit skill activation in Codex](https://developers.openai.com/blog/eval-skills).

После подключения skill владельцем и настройки локального stdio-сервера
откройте новую сессию Codex в доверенном проекте. Укажите реальные абсолютные
пути к бинарнику и workspace (пробелы допустимы); если клиент позволяет
задать рабочий каталог сервера, выберите каталог примера. Введите:

```text
Используй $dev-manager: проверь область доступа подключённого примера,
найди метку label и сообщи только относительный путь и диапазон строк.
Не читай текст исходника, не изменяй файлы и не запускай команды проекта.
```

Ожидается `src/fixture.rs:3–5`. Если skill или сервер недоступен, сообщите
об этом отдельно, не расширяя область доступа и не устанавливая ничего
автоматически. Тест Python MCP не подтверждает работу живой сессии Codex.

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
