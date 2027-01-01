# Архитектура

Коротко: Flask-приложение собирает `app.py`, правила и состояние ведёт `engine/`,
HTTP-поверхность — blueprints в `web/`, клиент — `static/app.js`.

## Точка сборки: `create_app(config)`

```python
app = create_app(Config.from_env())     # module-level `app` для gunicorn app:app
```

`Config` (`app_config.py`) — frozen dataclass; `Config.from_env()` читает
окружение один раз при старте. `app.config["RPG"]` хранит этот объект, а
модульные имена `app.py` (`NARRATION_MAX_TOKENS`, `LLM_SEM`, ...) получают
значения из него — это оставляет рабочими старые тесты, которые патчат
модульные имена через `patch.object(m, ...)`.

Фабрика вешает на приложение:

* `before_request` — `_require_access` (код приглашения), `_log_turn_id`
  (request-id из `X-Turn-Id` в лог), учёт присутствия;
* `after_request` — `_no_index`, `_gzip_json` (gzip для JSON и статики,
  `Cache-Control` для версионированных URL), `Cache-Control: no-store` на API;
* `errorhandler` — `PartyMissing` → 404, `PartyConflict` → 409, `sqlite3.Error` → 503,
  `_internal_error` → JSON для `/api/*` и HTML-заглушка для страниц;
* blueprints из `web/`: `chat`, `parties`, `saves`, `pages`, `admin`.

## Зависимости вьюх: `app.extensions["rpg"]`

Раньше `web/*` читали пространство имён `app.py` через самодельный прокси
(`_H()`, `Namespace` поверх `__dict__`). Это ломало статический анализ и IDE.
Теперь:

* `create_app` кладёт зависимости в `app.extensions["rpg"]` — это либо сам
  модуль `app.py` (обычный запуск), либо `Namespace` поверх его `globals()`
  (тесты, которые грузят `app.py` под другим именем);
* вьюхи берут их через `web._host.rpg()` = `current_app.extensions["rpg"]`;
  вне контекста запроса — последний зарегистрированный хост (тесты вызывают
  `api_chat()` напрямую).

Правило для нового кода: вьюха не импортирует `app` (это цикл); она зовёт
`rpg().X`. Имена, которые вьюха берёт через `rpg()`, перечислены в её вызовах —
это и есть контракт хоста.

## Один ход

1. `POST /api/chat` (`web/chat.py`) — разбор запроса, `PARTIES.turn(...)`
   (идемпотентность по `request_id`: повтор догоняет тот же черновик хода).
2. Slots: `LLM_SEM` (общий на воркеры семафор одновременных вызовов модели),
   `owner_slot(owner)` — один активный ход мастера на игрока (429 при втором).
3. Подготовка: история (`engine/history.py`), память (`engine/memory.py`),
   сводка (`SummaryStore`), бюджет токенов (`engine/token_policy.py`),
   подготовка хода (`engine/turns.py` → `prepare_narration`).
4. Потоковый вызов модели (`stream_narration`), дельта состояния извлекается
   либо отдельным вызовом (`extract_state`), либо из `[[STATE_DELTA]]` внутри
   ответа (`INLINE_STATE_ENABLED`).
5. `POST /api/state` — коммит: `commit_party_turn` применяет состояние, пишет
   историю, сдвигает ревизию, при необходимости отдаёт `state_patch` и
   планирует сводку. Ответ — `revision`, история, патч.
6. Клиент обновляет ленту и стейт-панель; при конфликте ревизии
   (`409 party_conflict`) перечитывает партию.

## Состояние, общее для воркеров

`engine/shared_state.py` (SQLite, WAL): `LlmSemaphore` (счётчик слотов с
истечением аренды), `OwnerSlots` (занятость владельца), `PresenceMap`
(присутствие по visitor_id), `SummaryStore` (сводки по сессиям).
Бюджет API — `engine/api_budget.py`, партии — `party_store.py` (таблица в
SQLite), учёт токенов — `token_usage.py` (таблица `model_usage`, схема
расширяется по whitelist-списку `USAGE_EXTRA_COLUMNS`).

Потолок параллелизма при `workers=2`, `threads=8`: не больше
`LLM_MAX_CONCURRENT` (по умолчанию 2) долгих запросов к модели одновременно;
остальные ждут слот до `LLM_QUEUE_TIMEOUT` и получают 503, если не дождались.
Долгий запрос занимает поток (gthread) до `LLM_TIMEOUT`. При росте нагрузки —
смотреть в сторону gevent/async, а не в сторону увеличения потоков.

## Логирование

`engine/logging_setup.py` — один канал вместо `print()`:

* логгеры `rpg.*` пишут в stdout одной строкой: время, уровень, имя, `turn=<id>`,
  сообщение;
* `turn=` ставит `before_request` из `X-Turn-Id` (или новый id), кладёт в
  `flask.g.turn_id`;
* `configure()` идемпотентна: повторный импорт `app.py` не добавляет второй
  обработчик.

В формате также `trace` — если включён `RPG_LOG_TRACE`.

## Фронтенд

`static/app.js` — глобальное состояние (`messages`, `state`, `busy`,
`draftTurn`, `partyRef`), создание процедурно. Разделы помечены баннерами
`═══ ... ═══`. Правила: весь HTML в DOM — только через `esc(...)`; `innerHTML`
с нетекстстовыми данными запрещён (страхует ESLint `no-unsanitized/property`
в CI). Лента чата — `aria-live="polite"`, после хода фокус возвращается в поле
ввода. Версия скрипта — `?v={{ app_revision }}`, для таких URL сервер отдаёт
`Cache-Control: public, max-age=31536000, immutable`.

## Приложения к релизу

* Манифест и архив строит `tools/build_release.py` — в CI (workflow `release`
  по тегу), не в корне дерева.
* Eval — `eval/run.py` (scripted-эталон в CI) и `eval/judge.py` (LLM-as-judge
  на фиксированном корпусе, история оценок в `eval/judge-history.json`).
* Нагрузочный прогон — `tools/load_test.py`; ожидаемые цифры — в README.
