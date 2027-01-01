# RPG ИИ-Мастер

Текстовая ролевая игра с ИИ-мастером: сервер на Flask + движок правил на Python,
клиент на одном JS-файле. Мастер (LLM) рассказывает, движок ведёт состояние:
броски, HP, инвентарь, квесты, опыт. Состояние хранится в SQLite.

> История выпусков — в [CHANGELOG.md](CHANGELOG.md).
> Устройство и потоки данных — в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Запуск локально

```bash
python -m pip install -r requirements.txt
cp .env.example .env            # или задайте переменные окружения вручную
python app.py                   # http://localhost:5000
```

Минимально нужен ключ провайдера: `OPENAI_API_KEY` (и при необходимости
`OPENAI_BASE_URL`, `OPENAI_MODEL`). Без него сервер поднимется, но ход мастера
не пройдёт.

## Деплой

Прод — Railway. Конфигурация лежит в `railway.json` и `Procfile`:

```
gunicorn app:app --bind 0.0.0.0:$PORT
```

Сборщик — Nixpacks, провайдер закреплён в `nixpacks.toml`: `providers = ["python"]`.
Nixpacks сам определяет только один провайдер, а `package.json` в корне (ESLint для
`static/*.js`, его гоняет CI) иначе уводит сборку в Node — `requirements.txt` не
устанавливается, контейнер падает с `gunicorn: command not found` (502). Node для деплоя
не нужен: ESLint живёт в GitHub Actions.

Флаги (`workers`, `threads`, `timeout`) приходят из `gunicorn.conf.py`, поэтому
команда запуска в дашборде Railway не может их отменить. По умолчанию:
2 воркера (gthread) × 8 потоков, `timeout` ≈ 2 × `LLM_TIMEOUT` + очередь.
Слоты модели, слоты владельцев, присутствие и память сводки лежат в SQLite
(`engine/shared_state.py`), а не в памяти процесса, поэтому второй воркер не
удваивает лимиты. Откат — `GUNICORN_WORKERS=1`.

Проверка живости: `GET /api/health`.

## Переменные окружения (основные)

| Переменная | По умолчанию | Смысл |
| --- | --- | --- |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL` | — | провайдер и модель мастера |
| `LLM_PROVIDER` | `openai` | выбор провайдера (`engine/provider.py`) |
| `LLM_TIMEOUT` | `300` | потолок одного вызова модели, с |
| `LLM_MAX_CONCURRENT` | `2` | общий на все воркеры лимит одновременных вызовов |
| `LLM_QUEUE_TIMEOUT` | `120` | ожидание свободного слота, с |
| `NARRATION_MAX_TOKENS` | `2300` | потолок длины ответа мастера |
| `NARRATION_SETUP_TOKENS` | `2200` | то же для вступительного хода |
| `ACCESS_CODES` | — | коды приглашения через запятую (пусто — контур открыт) |
| `PRESENCE_LIMIT` | `10` | сколько игроков одновременно в игре |
| `PRESENCE_TIMEOUT` | `90` | через сколько секунд тишины игрок считается ушедшим |
| `INLINE_STATE_ENABLED` | `1` | кооп: дельта состояния внутри ответа мастера |
| `ENGINE_BRIEF` | `0` | короткая выжимка правил вместо полного текста |
| `GUNICORN_WORKERS`, `GUNICORN_THREADS` | `2`, `8` | настройки gunicorn |
| `SAVES_DIR` | `saves/` | каталог сохранений (партии — в SQLite) |

Полный список — в `app_config.py` (`Config.from_env()`): каждая константа
читается один раз при старте и живёт в `Config`, а модульные имена `app.py`
получают значения из неё.

## Структура

```
app.py              фабрика create_app(), провайдер, извлечение состояния, маршруты-обвязка
app_config.py       Config — снимок окружения (frozen dataclass)
engine/             правила и состояние: turns, state, combat, quests, memory, rolls, ...
web/                blueprints: chat, parties, saves, pages, admin; _host.py — доступ к зависимостям
static/app.js       клиент (лента чата, стейт-панель, модалки, TTS, кодекс)
templates/          index.html, access.html, token_usage.html, waiting.html
party_store.py      партии в SQLite (WAL)
token_usage.py      учёт токенов (таблица model_usage)
engine/shared_state.py  Лимиты, слоты, presence и сводки, общие для воркеров
eval/               офлайн-прогон мастера по фиксированному корпусу
tools/              build_release.py, load_test.py, агент-ревьюер инвариантов
tests/              pytest-набор (и node-проверки фронтенда в tests/js/)
docs/ARCHITECTURE.md  как всё связано
```

## Проверки

```bash
python -m pytest -q                       # весь набор, офлайн, без ключей
python -m ruff check .                    # F и E9
node --check static/app.js
node tests/js/app_logic.test.cjs
python -m tools.agent.invariants --paths engine app.py campaign.py web
python -m eval.run --provider scripted --out /tmp/report-scripted
python -m eval.judge --provider scripted            # LLM-as-judge: офлайн-судья, история в eval/judge-history.json
npm run lint                              # ESLint, если установлен node_modules (CI ставит)
```

В CI (`.github/workflows/tests.yml`) на каждый push и PR идут: зависимости →
`pip-audit -r requirements.txt` → pytest под coverage (порог 92 в `.coveragerc`) →
ruff → node-проверки → ESLint → eval (scripted сверяется с эталоном) → judge (scripted-судья сверяется с историей) →
сплошной аудит инвариантов. Dependabot (`.github/dependabot.yml`) следит за
пинованными версиями из `requirements.txt`.

## Нагрузочный прогон и SLO

`tools/load_test.py` гоняет партии без сети и без модели: stage + commit с
фиктивным ответом мастера, проверяя, что партии не смешиваются.

```bash
python3 tools/load_test.py --parties 50 --turns 20
python3 tools/load_test.py --parties 16 --turns 100 --workers 8
```

Цифры, которые снимаем перед релизом (один воркер, временная SQLite в /tmp,
ноутбук разработчика) и считаем SLO:

| Сценарий | Партий × ходов | workers | RPS (ходов/с) | p95, мс |
| --- | --- | --- | --- | --- |
| baseline | 50 × 20 | 1 | 781 | 1.63 |
| параллельно | 16 × 100 | 8 | 747 | 21.0 |

Цифры — медиана трёх прогонов Alpha 7.8.0; RPS и p95 печатает сам `tools/load_test.py`.

Эти цифры — про движок и хранилище, а не про модель: LLM-вызовы сюда не входят.
Падение RPS или рост p95 относительно таблицы больше чем на 20 % — повод
посмотреть на изменения в `engine/turns.py`, `party_store.py`, `web/chat.py`.

## Релиз

Каталог релиза (манифест sha256 по дереву + полный zip) собирается **не в корне
репозитория, а в CI**:

```
python3 tools/build_release.py            # локально: manifest-<имя>.json и zip рядом
```

В CI это делает workflow `release` по тегу `v*`: кладёт артефакты в черновик
GitHub Release (`manifest-alpha<X.Y.Z>-full-project.json`,
`alpha<X.Y.Z>-full-project.zip`). В дереве эти файлы не хранятся — старые
манифесты и архивы в корне не нужны. Формат имени и сама сборка —
`tools/build_release.py`, покрыта `tests/test_alpha755_build_release.py`.

Порядок выпуска:

1. `APP_REVISION` в `app.py` — `world-alphaX.Y.Z`;
2. секция `## Alpha X.Y.Z — ...` в `CHANGELOG.md` (старые не переписываются);
3. `pytest`, `ruff`, eval, `load_test` — как выше;
4. тег `vX.Y.Z` → workflow `release` собирает манифест и архив.

## Правила ведения

* История выпусков — только `CHANGELOG.md`; отдельные `README-alpha*`,
  `RELEASE-alpha*`, `*.patch` в корне не появляются (это стережёт тест).
* Манифест и zip в корне не хранятся: их генерирует выпускной workflow.
* Документация — `README.md`, `docs/ARCHITECTURE.md`, `CHANGELOG.md`;
  однотемные файлы не размножаем.
