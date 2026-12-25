# Offline test example / Локальный пример тестов

**Requirements:** Dev Manager and Python 3 on PATH as `python`. No
dependencies to install, network services, or runtime data outside this example.

Run both commands from this directory:

```sh
dm test probe
dm --env failure test probe
```

The first command loads `probe/fixture.txt` from the service working directory
and prints `DM_EXAMPLE_PASS`. The second uses `dm.failure.yaml`, prints
`DM_EXAMPLE_EXPECTED_FAILURE` to stderr and exits nonzero. The probe exits 7;
Dev Manager reports failure with its own nonzero command status.

**Требования:** Dev Manager и Python 3, доступный как `python`. Команды
выполняются из этой папки. Первая проверяет рабочий каталог сервиса и
успешный вывод; вторая через `dm.failure.yaml` запускает намеренно падающий
тест. Программа возвращает 7, а Dev Manager завершает команду со своим
ненулевым статусом. Сеть и установка зависимостей не нужны.

To repeat the verification with your local build / Проверка локальной сборки:

```sh
python verify.py path/to/dm
```

On Windows pass the path to `dm.exe`. The verifier uses a disposable copy
in a path containing spaces and Cyrillic characters, checks LF and CRLF,
and confirms that incorrect fixture contents still fail.


The verifier also passes `DM_ENV=failure` only to the child process and
checks that `dm --env success test probe` takes precedence. It does not
change your shell environment.

Проверка передаёт `DM_ENV=failure` только дочернему процессу и
подтверждает, что `dm --env success test probe` имеет приоритет.
Переменные в вашей оболочке не меняются.

### Offline Lua regression / Локальная проверка Lua

`python examples/local-test/verify_lua.py target/debug/dm` (Windows: `target/debug/dm.exe`)
checks real `dm lua --dry-run` syntax without executing the file, invalid syntax,
relative paths in a Unicode temporary directory, a fixture environment value,
exact UTF-8/CRLF file bytes, and explicit Lua failure with nonzero exit/stderr.
The regular `verify.py` runs this check too. It never contacts a server or changes
an existing project; all fixture writes are temporary. Script argument forwarding
and runtime timeouts are not tested by this example.

Проверка выполняет настоящий Lua CLI в изолированной папке: синтаксис без
исполнения, неверный синтаксис, относительные пути, переменную окружения,
точные байты UTF-8/CRLF и ненулевой статус при ошибке. Сетевых запросов нет;
передача аргументов и тайм-аут исполнения не проверяются.
