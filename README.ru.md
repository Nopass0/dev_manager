<p align="center">
  <img src="./assets/hero-banner.svg" alt="Dev Manager — единый менеджер разработки микросервисов" width="880"/>
</p>

<p align="center">
  <strong>Единый менеджер разработки: оркестрация микросервисов, git-автоматизация, анализ кода и деплой — из одной консоли.</strong>
</p>

<p align="center">
  <a href="https://github.com/Nopass0/dev_manager/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Nopass0/dev_manager/actions/workflows/ci.yml/badge.svg"/></a>
  <img alt="Rust" src="https://img.shields.io/badge/Rust-nightly%201.93-dea584?logo=rust&logoColor=white"/>
  <img alt="Платформы" src="https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20macOS-blue"/>
  <img alt="Лицензия" src="https://img.shields.io/badge/license-MIT-green"/>
  <img alt="Команды" src="https://img.shields.io/badge/команд-50+-orange"/>
  <img alt="Языки" src="https://img.shields.io/badge/tree--sitter-Rust%20%7C%20JS%20%7C%20TS%20%7C%20Go%20%7C%20Python-purple"/>
</p>

<p align="center">
  <a href="#быстрый-старт">🚀 Быстрый старт</a> ·
  <a href="#возможности">✨ Возможности</a> ·
  <a href="./examples/">📁 Примеры</a> ·
  <a href="#recipes--типовые-сценарии">📖 Recipes</a> ·
  <a href="./CONTRIBUTING.md">🤝 Контрибьюторам</a> ·
  <a href="./README.en.md">🇬🇧 English</a>
</p>

---

`dm` упрощает жизнь в монорепозитории (или мультрепозитории) с микросервисами:
один `dm.yaml` описывает весь проект, а `dm start` поднимает все сервисы с
горячей перезагрузкой, мультиплексирует их логи в одну консоль и следит за
изменениями кода. Git-команды, тесты, линтеры и деплой — тоже через `dm`.

<p align="center"><em>Как выглядит <code>dm start</code>:</em></p>
<p align="center">
  <img src="./assets/demo-start.svg" alt="Демо dm start: цветные логи, hot-reload, корректный останов" width="680"/>
</p>


---

## Возможности

- 🚀 **Оркестрация процессов** — запуск всех микросервисов с очередью (`order`)
  и задержками (`delay_ms`), гарантированное убийство всего дерева подпроцессов
  при остановке/перезапуске. **Лимиты памяти** (`resources.memory_mb`) с
  мониторингом: уведомление или kill при превышении.
- 📜 **Единая консоль логов** — цветные префиксы `[service]`; `STDERR` означает поток, а не ошибку Dev Manager (`ERR`). Некорректные байты UTF-8 отображаются как `�`, не прерывая вывод.
- 🧬 **Гибкий конфиг** — наследование (`extends`), окружения (`dm.<env>.yaml` +
  `--env`/`DM_ENV`), интерполяция `{{var}}`/`${VAR}`, глобальные `defaults:`,
  профили и теги, `only_on:` фильтр по окружениям.
- 🏗 **Шаблоны проектов** — `dm init --template=bun-elysia` создаёт готовый
  backend/frontend с рабочим health-эндпоинтом. 7 встроенных шаблонов
  (Bun/Elysia, Bun/Express, Go, Rust/axum, Next.js/shadcn, React/Vite, Python/FastAPI).
- 🔄 **Hot reload** — watcher отслеживает файлы и перезапусвает нужный сервис.
- 🔧 **Git-автоматизация** — `dm commit` (multi-repo), `dm commit auto` (сообщение
  из изменённых символов через tree-sitter), `dm git stash/branch/rebase` (cross-repo),
  conventional commits + авто-CHANGELOG, semver bump.
- 🗄 **БД и Docker** — `dm db migrate/seed/reset/shell` и `dm docker up/down/logs/ps`.
- 📦 **Единый `.env`** — переменные с секциями `[service]` раскидываются по сервисам.
- 🔍 **Анализ кода** — DRY/KISS/дубликаты/unused + `dm grep/replace/refs/secrets`,
  `dm gen diagram` (Mermaid из графа импортов), `dm todo` (реестр TODO/FIXME).
- 🔔 **Уведомления** — webhook (Slack/Telegram/Discord) + desktop **toast**
  (auto-dismiss, не модальные message-box'ы) о крэшах/тестах/превышении лимитов.
- 🌐 **Деплой по SSH** — цели с триггерами `manual`/`after_commit`/`after_push`.
- 🪟🐧 **Кросс-платформенность** — Windows и Linux наравне; oneliner-установка с
  автоматическим добавлением в PATH.

  conventional commits + авто-CHANGELOG.
- 🗄 **БД и Docker** — `dm db migrate/seed/reset/shell` и `dm docker up/down/logs/ps`.
- 📦 **Единый `.env`** — переменные с секциями `[service]` раскидываются по сервисам.
- 🔍 **Анализ кода** — DRY/KISS/дубликаты/unused + `dm grep/replace/refs/secrets`,
  `dm gen diagram` (Mermaid из графа импортов).
- 🔔 **Уведомления** — webhook (Slack/Telegram/Discord) + desktop о крэшах/тестах.
- 🌐 **Деплой по SSH** — цели с триггерами `manual`/`after_commit`/`after_push`.
- 🪟🐧 **Кросс-платформенность** — Windows и Linux наравне; oneliner-установка с
  автоматическим добавлением в PATH.

---

## Установка

### Windows (PowerShell)
```powershell
iwr -useb https://raw.githubusercontent.com/Nopass0/dev_manager/main/scripts/install.ps1 | iex
```

### Linux / macOS
```sh
curl -fsSL https://raw.githubusercontent.com/Nopass0/dev_manager/main/scripts/install.sh | sh
```

Оба скрипта скачивают бинарник под архитектуру вашей ОС, распаковывают его и
**добавляют каталог в PATH** (постоянно). После установки перезапустите терминал.

> ⚠️ Замените `Nopass0/dev_manager` на реальный путь репозитория после публикации.

### Из исходников (для разработки)
```sh
git clone https://github.com/Nopass0/dev_manager
cd dev_manager
cargo build --release      # бинарник: target/release/dm
cargo install --path crates/dm-cli   # установить в ~/.cargo/bin
```

**Требования для сборки:** Rust nightly 1.93 (закреплён в `rust-toolchain.toml`),
C-компилятор (MSVC Build Tools на Windows, gcc/clang на Linux) — нужен для
tree-sitter-грамматик. Системный `git` — для git-команд.

---

## Быстрый старт

```sh
# 1. В корне проекта создайте конфиг:
dm init                      # → dm.yaml из шаблона

# 2. Отредактируйте dm.yaml под свои сервисы (см. dm.example.yaml)

# 3. Bootstrap: установить зависимости + .env + поднять инфру за раз:
dm setup

# 4. Запустите все сервисы с горячей перезагрузкой:
dm start                     # Ctrl+C — корректный останов

# В другом терминале:
dm status                    # таблица статусов
dm commit "feat: новый эндпоинт"   # коммит во все репо
dm commit auto               # сообщение из изменённых символов
dm push                      # пуш каждого репо в свой origin
dm lint                      # DRY/KISS/unused/duplicates
dm test                      # тесты сервисов
```

## 🏗 Шаблоны проектов (`dm init --template=...`)

Создайте готовый проект одной командой — с рабочим health-эндпоинтом,
структурой каталогов и автозаписью в `dm.yaml`:

```sh
# Список доступных шаблонов:
dm init --list-templates

# Создать backend на Bun + Elysia в текущем каталоге:
dm init --template=bun-elysia --name=myapi
dm setup && dm start    # → http://localhost:3000/health

# Или фронтенд на Next.js + shadcn/ui:
dm init --template=next-shadcn --name=myapp
```

| Шаблон | Стек | Порт |
|---|---|---|
| `bun-elysia` | Bun + Elysia (TS, hot-reload) | 3000 |
| `bun-express` | Bun + Express (TS) | 3000 |
| `go-api` | Go (net/http) | 8080 |
| `rust-axum` | Rust + axum | 8080 |
| `python-fastapi` | Python + FastAPI (uvicorn) | 8000 |
| `next-shadcn` | Next.js + shadcn/ui + Tailwind + Lucide | 3000 |
| `react-vite` | React + Vite + Tailwind + Lucide | 5173 |

### Добавление нового сервиса в существующий проект

```sh
# Создаёт ./auth с готовым кодом + АВТОдобавлением в dm.yaml:
dm new service auth --template=rust-axum
# → services/auth/ с рабочим /health эндпоинтом
# → запись в dm.yaml с правильным path: ./auth
```

## Лимиты ресурсов процесса

Контролируйте прожорливые сервисы. В `dm.yaml`:

```yaml
services:
  ml:
    path: ./services/ml
    language: python
    resources:
      memory_mb: 512          # лимит ОЗУ
      on_exceed: notify       # notify (по умолчанию) или kill
```

При превышении `dm` шлёт toast-уведомление (Windows) / `notify-send` (Linux)
и, при `on_exceed: kill`, — перезапускает сервис.

---

## Готовые примеры проектов

В каталоге [`examples/`](./examples/) — три рабочих проекта с `dm.yaml`:

| Пример | Что демонстрирует |
|---|---|
| [**fullstack**](./examples/fullstack/) | Rust API + Vite-фронт + Postgres/Redis в Docker: профили, depends_on, health-checks, before_start, aliases |
| [**multi-repo**](./examples/multi-repo/) | Микросервисы в отдельных git-репозиториях: cross-repo commit/push/update |
| [**polyglot**](./examples/polyglot/) | Rust + Go + Python: наследование (`extends`), окружения (`dm.<env>.yaml`), `only_on` |

Каждый пример валидируется (`dm config validate`) и снабжён собственным README.

```

---

## Минимальный `dm.yaml`

```yaml
version: 1
project_name: my-app
env_file: .env

services:
  api:
    path: ./services/api
    language: rust
    tags: [backend]         # фильтр --tag=backend
    depends_on: [db]        # не стартует, пока db не healthy
    health:
      kind: http
      url: http://localhost:8080/health
      warmup_secs: 2
  web:
    path: ./services/web
    language: vite
    order: 20
    delay_ms: 500

profiles:
  min:
    services: [api]         # dm start --profile=min

linter:
  dr: true
  kiss: true
  unused_code: true
  duplicates: true
```

Полная схема и все опции — в [docs/ru/configuration.md](./docs/ru/configuration.md).

---

## Команды

| Команда | Описание |
|---|---|
| `dm init` / `dm new service\|route\|component\|test\|migration` | Создать конфиг / артефакты |
| `dm start` | Запуск (`--only/--skip/--tag/--profile/--affected/--dry-run/--wait`, глобальный `--env`) |
| `dm stop` / `dm restart <svc>` | Остановить / перезапустить |
| `dm status` / `dm logs [svc]` / `dm top` / `dm dashboard` | Статус, логи, live-таблицы |
| `dm build [svc] [--release]` | Унифицированная сборка |
| `dm clean [--target=all\|cache\|branches\|docker] [-y]` | Умная очистка проекта |
| `dm history` / `dm list services\|profiles\|tags\|deploy\|db` | Обзор активности и сущностей |
| `dm db migrate\|seed\|reset\|shell` | БД (postgres/sqlite/redis/mongo/mysql) |
| `dm docker up\|down\|logs\|ps` | Docker/Compose инфраструктура |
| `dm gen diagram` | Mermaid-диаграмма архитектуры |
| `dm grep <pat>` / `dm replace <old> <new>` / `dm refs <sym>` / `dm secrets` | Поиск/замена/секреты |
| `dm format` / `dm lint [svc]` | Форматирование / анализ кода |
| `dm watch [svc] -- <cmd>` / `dm hooks install` | Watcher-runner / git-хуки |
| `dm commit [target] "msg"` / `dm commit auto` / `dm push` / `dm git stash\|branch\|rebase` | Git-автоматизация |
| `dm release <patch\|minor\|major>` | SemVer-bump + авто-CHANGELOG |
| `dm test [svc]` / `dm deps audit\|outdated` | Тесты / аудит зависимостей |
| `dm doctor` / `dm config list\|get\|edit\|validate` | Диагностика / конфиг |
| `dm ping <svc>` / `dm url <svc>` / `dm open` / `dm ports` / `dm kill` / `dm exec` / `dm shell` | Проверки/процессы/команды |
| `dm deploy <name>` / `dm env sync` / `dm cache clear` | Деплой / .env / кэши |
| `dm completions <shell>` / `dm install` / `dm version` | Автодополнение / PATH / версия |

Подробно — в [docs/ru/commands.md](./docs/ru/commands.md).

---

## Архитектура

Cargo workspace из 7 crate'ов с чёткими границами:

```
crates/
├── dm-core       конфиг dm.yaml, единый .env, модель проекта, ошибки
├── dm-runtime    оркестрация процессов, kill_tree, watcher, стрим логов, notify
├── dm-cli        бинарь dm: 50+ команд, цветной вывод, shell-абстракция
├── dm-vcs        git (через CLI), commit/push multi-repo, commit auto, semver
├── dm-analysis   tree-sitter: символы, doc-комментарии, DRY/KISS/unused, graph, search
├── dm-deploy     SSH-деплой (russh, каркас)
└── dm-installer  установка в PATH (Win+Linux), oneliner-скрипты
```

Весь код документирован Rust-doc-комментариями (`///` на каждой публичной
функции/структуре, `//!` в начале модуля). Сгенерировать HTML-документацию:
```sh
cargo doc --workspace --open
```

Принципы: **DRY**, **KISS**, единая система ошибок, feature-флаги для тяжёлых
подсистем, 83 unit-теста (`cargo test --workspace`).

---

## Recipes — типовые сценарии

### Поднять проект с нуля (онбординг новичка)
```sh
dm setup          # зависимости + .env + compose за один заход
dm start          # запуск с hot-reload
```

### Добавить новый микросервис
```sh
dm new service payments --lang=go   # скаффолд + автозапись в dm.yaml
dm setup                            # поставить зависимости
dm start --only=payments            # погонять изолированно
```

### Разработка с горячей перезагрузкой
```sh
dm start          # watcher отслеживает .rs/.go/.ts и перезапусвает сервис
# изменили api/src/handlers.rs → dm сам перезапустит api
```
При 5 падениях подряд сработает auto-recovery (стоп + уведомление).

### Полный цикл git без переключения каталогов
```sh
dm update                              # git pull во всех репо
dm test                                # тесты всех сервисов
dm commit auto                         # сообщение из изменённых символов
dm push                                # пуш каждого репо в свой origin
dm release patch                       # bump версии + авто-CHANGELOG
```

### Поиск и устранение долга
```sh
dm todo              # реестр TODO/FIXME/HACK
dm lint              # DRY/KISS/unused/duplicates
dm secrets           # утёкшие ключи/токены
dm refs UserService  # все использования символа
dm clean --target=branches -y   # удалить слитые orphan-ветки
```

### Диагностика проблем
```sh
dm doctor            # версии инструментов, занятые порты
dm ports             # кто слушает 3000/3001/5173/8080/5432/6379
dm ports --free=3001  # освободить порт
dm kill :3001        # убить по порту
dm history           # что коммитили недавно
```

### Свой шорткат
```yaml
# dm.yaml
aliases:
  dbq: "dm db shell"
  re: "dm restart api"
```
```sh
dm alias dbq         # выполнит dm db shell
```

---

## Troubleshooting

| Симптом | Решение |
|---|---|
| `dm: command not found` после установки | Перезапустите терминал; проверьте PATH (`echo $PATH` / `Get-Item Env:Path`) |
| `error: missing field path` при валидации | У сервиса не задано `path:` — это единственное обязательное поле сервиса |
| Сервис не стартует | `dm doctor` (проверка инструментов), `dm logs <svc>` (вывод процесса) |
| Сервис падает циклически | Auto-recovery остановит после 5 раз; проверьте `dm logs` на причину |
| Порт занят | `dm ports` → кто занял; `dm ports --free=PORT` или `dm kill :PORT` |
| tree-sitter не собирается | Нужен C-компилятор: MSVC Build Tools (Windows) или gcc (Linux) |
| `dm commit` падает | Нужен системный `git` в PATH; все git-операции идут через него |
| `dm docker` не работает | Нужен `docker` (v2 `docker compose` или `docker-compose`) в PATH |

Подробнее — в [docs/ru/installation.md](./docs/ru/installation.md).

## Кросс-платформенность

Dev Manager работает на **Windows и Linux/macOS наравне**. Все платформенные
детали инкапсулированы:

| Операция | Windows | Linux/macOS |
|---|---|---|
| Запуск команд | `cmd /C` | `sh -c` |
| Убийство дерева процессов | Job Objects (через `kill_tree`) | process groups |
| Установка в PATH | `[Environment]::SetEnvironmentVariable` | `~/.bashrc`/`~/.zshrc` |
| Desktop-уведомления | `msg` | `notify-send` / `osascript` |
| Поиск PID по порту | `netstat -ano` | `lsof -ti :PORT` |

Единый модуль `dm-cli/src/shell.rs` скрывает различия — команды пишутся
платформо-нейтрально.

## Документация и примеры

**Документация:**
- 📖 [Начало работы](./docs/ru/getting-started.md)
- ⚙️ [Конфигурация `dm.yaml`](./docs/ru/configuration.md)
- 🎛 [Команды](./docs/ru/commands.md)
- 🌿 [Multi-repo commit/push](./docs/ru/multi-repo.md)
- 🔬 [Анализ кода](./docs/ru/code-analysis.md)
- 🗂 [Единый `.env`](./docs/ru/env-sync.md)
- 🚀 [Деплой](./docs/ru/deploy.md)
- 📥 [Установка](./docs/ru/installation.md)
- 🤝 [Контрибьюторам (CONTRIBUTING)](./CONTRIBUTING.md)

**Примеры проектов** (`examples/`):
- [fullstack](./examples/fullstack/) — Rust API + Vite + Postgres/Redis
- [multi-repo](./examples/multi-repo/) — отдельные git-репозитории
- [polyglot](./examples/polyglot/) — Rust + Go + Python с наследованием
- [go-monorepo](./examples/go-monorepo/) — Go-монорепозиторий
- [python-microservices](./examples/python-microservices/) — FastAPI + Celery

**Карточка-статус:**

<p align="center">
  <img src="./assets/demo-status.svg" alt="Демо dm status: таблица сервисов" width="620"/>
</p>

---

## Лицензия

[MIT](./LICENSE)

---

<details>
<summary><b>⭐ Если проект полезен — поставьте звезду!</b></summary>

Звёзды помогают другим разработчикам найти Dev Manager. Также приветствуются
[Issues](https://github.com/Nopass0/dev_manager/issues) с идеями и
[Pull Requests](https://github.com/Nopass0/dev_manager/pulls).
</details>

**Локальная Kanban-доска:** Вспомогательные технологии могут переходить по именованным колонкам и узнавать число видимых карточек из общего числа. Поиск по названиям, описаниям и меткам не меняет порядок; доска отличает пустую колонку от отсутствия совпадений. Ctrl+Shift+F переводит фокус в поиск, не отвлекая от ввода в форме. Enter в поиске переводит фокус на редактирование первой найденной карточки, Shift+Enter — последней. Во время составления символов через IME Enter не уводит фокус из поиска. После подтверждения текста нажмите Enter ещё раз, чтобы перейти к карточке. В полях добавления и редактирования названия Enter во время ввода через IME не сохраняет карточку. Нажмите Enter после подтверждения текста. Enter и кнопка перехода работают и при фильтрации только по метке или приоритету. Escape на карточке или её кнопке «Изменить» возвращает в поиск без сброса фильтров. Стрелки вверх и вниз на самой карточке или её кнопке «Изменить» переводят фокус между видимыми результатами, а Home и End перескакивают к первому и последнему. Page Up и Page Down переходят к первому результату в предыдущей или следующей колонке, пропуская колонки без совпадений. Стрелки влево и вправо переходят к той же строке в соседней колонке с результатами. Если строк меньше, фокус переходит к последней видимой карточке. Фокус остаётся на карточке или кнопке — там, откуда вы начали. Карточки не перемещаются. Действия карточки передают её название программе чтения с экрана, в том числе после переноса. Карточку можно поставить в точное место мышью, касанием или с клавиатуры. Нажмите Esc до отпускания мыши, чтобы отменить перенос без сохранения. На сенсорном экране второе касание или Esc на подключённой клавиатуре отменяет активный перенос без записи. Если отпустить карточку вне колонок, перенос не сохраняется. [`dm board`](docs-md/ru/commands.md#dm-board). [Проверка старой доски](docs-md/ru/commands.md#dm-board) проверяет сохранность данных и отказ записи на временной копии. При конфликте между вкладками доска перечитывается без повторной записи. Если карточку уже удалили, диалог переноса закроется и фокус вернётся в поле добавления. Есть системная, светлая и тёмная темы. Карточки с описанием, метками или приоритетом показывают «Детали» без записи на диск. Раскрытые детали не закрываются при обновлении доски в той же вкладке. Если во время перемещения перейти клавиатурой к «Деталям» этой карточки, Enter продолжит открывать и закрывать их после переноса. Фильтр по метке работает вместе с поиском и не меняет порядок карточек. Фильтр по приоритету работает вместе с поиском и меткой, в том числе для карточек без приоритета. «Сбросить фильтры» очищает все три ограничения, не затрагивая черновик или карточки. Кнопка «Изменить» сохраняет название и описание, не меняя позицию, метки и приоритет. Если другая вкладка сохранила правку первой, ваш черновик останется в форме. Пока карточка сохраняется, можно набрать следующую: заголовок останется в поле. Запоздалый ответ о перемещении не забирает фокус из поиска или с кнопки другой карточки. Если ответ на перенос потерян или после сохранения не загрузились карточки, **Обновить доску** перечитает данные без повторной записи. Если во время перемещения перейти клавишей Tab к редактированию этой же карточки, после загрузки Enter откроет редактор. При нескольких результатах к последней карточке можно перейти отдельной кнопкой, в том числе с телефона.

Доска сразу учитывает настройку уменьшения движения, не сбрасывая выбранную позицию в открытом диалоге переноса. Escape закрывает диалог, возвращает фокус и не сохраняет выбранную позицию.

Идентификатор удалённой карточки Kanban не используется повторно: старая вкладка не сможет переместить новую карточку по старому ID. Если исчерпан 64-битный счётчик ID, новая карточка не добавляется даже после удаления последней и перезапуска.

Если файл доски повреждён (не совпала контрольная сумма, неверный UTF-8 или отсутствует/некорректен JSON), чтение и изменения возвращают ошибку, не заменяя файл пустой доской. После восстановления корректной копии пользователь явно повторяет действие.

[Браузерная проверка формы](docs-md/ru/commands.md#dm-board) сама запускает и удаляет временную доску.
