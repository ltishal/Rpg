# tests/ — индекс тестов

Всё, что проверяет проект, лежит здесь: 128 файлов `test_*.py`, на Alpha 7.6.9 —
2541 тестов и 1025 подтестов, около 34 секунд на прогон. Сеть и ключи не нужны:
модель везде подменяется заглушкой, eval идёт с `--provider scripted`.

## Запуск

    python3 -m pytest -q                              # все тесты
    python3 -m unittest discover -s tests -q          # то же на unittest
    coverage run -m pytest -q && coverage report      # с покрытием, порог 92% в .coveragerc
    ruff check .                                      # линтер (только F и E9, ruff.toml)
    node --check static/app.js                        # синтаксис скрипта страницы
    node tests/js/app_logic.test.cjs                  # чистая логика скрипта в node
    python3 tools/build_release.py                    # манифест и zip выпуска

## Правила

  * новый выпуск — новый файл `tests/test_alphaNNN_имя.py`; старые файлы не
    удаляются и не переписываются (как и разделы README.txt);
  * тест проверяет поведение, а не строку в исходнике: если можно посчитать
    результат вызовом функции — считаем вызовом;
  * тесты не ходят в сеть и не требуют переменных окружения;
  * в CI (`.github/workflows/tests.yml`) идут: coverage-прогон с порогом 92%,
    сплошной аудит инвариантов, `ruff check .`, node-проверки скрипта страницы
    и сверка eval-отчёта.

## Файлы

| Файл | Тестов | Что проверяет |
|---|---:|---|
| `test_agent_tools.py` | 13 | Страховка для самих агентов: сканер ловит известный баг, мутатор видит охрану |
| `test_alpha753_agent_tools.py` | 90 | Агентские инструменты tools/agent/* целиком: invariants, mutate, repro, reviewer, run |
| `test_alpha753_coverage_gaps.py` | 64 | Хвосты движка: quests (формат, слияние, apply_quest_events), state (списки, команды, умения), turns (пропуск проверки, лист персонажа) |
| `test_alpha754_static_app_js.py` | 6 | Скрипт страницы вынесен в static/app.js: шаблон без inline-JS, один <script src>, /static/app.js отдаётся клиенту |
| `test_alpha756_history_window.py` | 18 | Окно истории на сервере: страницы `/api/parties/<id>/history`, `?tail`/`?window`, быстрый путь коммита с `history_offset`, строки клиента в static/app.js |
| `test_alpha756_memory.py` | 35 | Память 7.5.6: ключевые события, обещания и долги, память отношений NPC, кэш подготовки, оценка токенов и fit_context |
| `test_alpha759_coin_find.py` | 15 | Находка монет доходит до кошелька: сумма и глагол взятия в реплике, цитата мастера, отказ в журнале |
| `test_alpha760_master_refusals.py` | 13 | Отказы прошлого хода доходят до листа мастера: `for_master`, `turn_refusals`, одна строка в листе, не живёт дольше хода, состояние одинаково без слушателя |
| `test_alpha760_verb_lexicon.py` | 11 | Словарь глаголов `VERBS`: семья в любую форму, куски с `=` целиком, нет мёртвых и недостающих семей, регулярки читают «нашёл/нашла/сгрёб» |
| `test_alpha761_trait_threat_and_find_sum.py` | 15 | Черта `threat`/`combat_profile` в `traits` даёт бойцу HP, находка суммируется по предложениям, `evidence_ok` не зависит от регистра |
| `test_alpha762_structured_events.py` | 35 | Структурированные события хода (`events`): движок сам считает кошелёк, инвентарь и опыт, синонимичные формулировки дают один лист, расхождения «реплика ↔ лист» измеряются |
| `test_alpha763_hp_events_and_gap_report.py` | 37 | HP-события хода (`hp_lose`/`hp_gain`), старшинство броска и отдыха, расхождения по предметам/опыту/HP, сводка и `tools/gap_report.py` |
| `test_alpha764_hp_targets_and_item_handoff.py` | 46 | HP-события с целью (`target`) и максимумом HP (`max_hp_lose`/`max_hp_gain`), старшинство броска, обратное расхождение по предметам по реестру мира |
| `test_alpha765_profile_from_hp_event_and_narrated_items.py` | 31 | Боевой профиль существу по HP-событию (класс угрозы), имена вручённых предметов из реплики (`handed_item_names`), обратное расхождение по предметам без реестра |
| `test_alpha766_daily_limit_optional.py` | 14 | Дневной лимит обращений к ИИ необязателен: по умолчанию его нет — `ApiBudget` без пределов (None/0/отрицательное) считает, но не блокирует; `limit_from_env` (0/off/none/пусто — без предела); app.py в подпроцессе |
| `test_alpha758_context_reserve.py` | 9 | Финальная проверка контекста с резервом под ответ: answer_budget, shrink_projection, _fit_final, token_diag |
| `test_alpha758_memory_ids.py` | 15 | Обязательства и события по id сущности (who_id, entity_id), миграция старых записей по однозначному имени |
| `test_alpha758_store_resilience.py` | 16 | Стенд с потоками, копия базы по времени, PRAGMA quick_check на старте и после копии, откат на целую копию |
| `test_alpha757_hardening.py` | 27 | Память 7.5.7: отношения по id сущности, сроки обязательств, закреплённые события, основы слов, TTL резерва хода, копии и версия схемы, слот владельца, повтор после сбоя провайдера, потоки gunicorn, вкладки, нагрузочный стенд |
| `test_alpha755_static_js.py` | 10 | Версия у скрипта (?v=APP_REVISION), шаг node --check в CI, прогон tests/js/app_logic.test.cjs |
| `test_alpha755_build_release.py` | 20 | tools/build_release.py: имя выпуска из APP_REVISION, манифест sha256, zip с манифестом внутри, CLI |
| `test_alpha755_coverage_campaign.py` | 63 | campaign.py: броски, часы, повестка, wait, контекст заметок и фактов; защита targets в pending_check |
| `test_alpha755_coverage_state.py` | 44 | engine/state.py: письма, передачи, квитанции, снятие предметов, слияние листа |
| `test_alpha755_coverage_eval.py` | 26 | eval/run.py: обрывы, не-объект, чужие типы, падение apply_state, отчёты, CLI |
| `test_alpha755_coverage_app.py` | 32 | app.py: подсказки ошибок, параметры модели, откаты, gzip, окружение, присутствие, сохранения |
| `test_alpha31_regression.py` | 15 | Regression cases found in the Alpha 3 audit, no paid model calls |
| `test_alpha3_rules.py` | 8 | правила 3.x: сервер сам считает попадание, сопротивление, ману и кулдаун; чужую цель атаковать нельзя; профиль не принимает произвольные числа и кости |
| `test_alpha4.py` | 8 | конструктор: пять типов чертежей за один ход, отклонённая формула не попадает в книгу рецептов, цена из живой сцены, подтверждение покупки |
| `test_alpha41.py` | 11 | караван: NPC и противники из открытия, карточки гоблинов из следующих сцен, одинаковое стартовое здоровье |
| `test_alpha411.py` | 5 | прилавок: повторное предложение, остатки, покупка по соседней квитанции, побег сохраняет hp |
| `test_alpha412.py` | 5 | рынок: цены из живых ответов, подтверждение только по цитате, остатки чужого товара не меняют предложение |
| `test_alpha5.py` | 4 | групповой бой: смена цели, инициатива, побег, отступление, явные цели |
| `test_alpha51.py` | 11 | укрытия и выстрелы: одна DC на укрытие, броня, тренировочные существа |
| `test_alpha52_levels.py` | 13 | Level curve (engine/rewards.py) |
| `test_alpha52_names.py` | 8 | One name comparison for the whole engine (Alpha 5.3.2) |
| `test_alpha53_eval.py` | 15 | Guards for the eval harness itself |
| `test_alpha53_provider.py` | 11 | Provider selection is config, and config that silently flips costs a day of debugging |
| `test_alpha546_death.py` | 42 | Alpha 5.4.6: режим смерти — мягкий, обычный, жёсткий |
| `test_alpha547_choices.py` | 70 | Alpha 5.4.7: что делать после гибели — новая жизнь, откат, конец истории |
| `test_alpha54_runtime.py` | 39 | Alpha 5.4: turn journal, solo delta validation, latency percentiles, smoke test, log corpus |
| `test_alpha550_offline_fixes.py` | 28 | Alpha 5.4.10: ошибки, найденные независимой проверкой 5.4.6 |
| `test_alpha55_defense.py` | 33 | Alpha 5.4.3: одна Защита на класс существа, поправка — только на ситуацию |
| `test_alpha56_evidence.py` | 19 | Alpha 5.4.4: улика по словам, hp решает смерть, льгота не платится дважды |
| `test_alpha57_hp_evidence.py` | 16 | Alpha 5.4.5: улика для урона по герою сравнивается по словам |
| `test_alpha58_enemy_hp.py` | 12 | Alpha 5.8: HP противника виден с первого хода боя |
| `test_alpha592_inventory_economy.py` | 19 | Предмет из рук НПС и деньги за товар должны доходить до листа героя |
| `test_alpha593_eval_baseline.py` | 16 | The eval must be able to measure silence, not just success |
| `test_alpha594_per_field_delta.py` | 25 | One bad field used to throw away the whole delta |
| `test_alpha595_nested_rejections.py` | 22 | The engine already refused nested elements; now it says so |
| `test_alpha596_repair.py` | 27 | Three fixes, one each: the ruler, the fence, and the second question |
| `test_alpha597_inert_and_format.py` | 24 | The fourth outcome, one policy for empty deltas, and a retry that says what went wrong |
| `test_alpha598_parser_and_schema.py` | 17 | One parser, a schema marker, a witness for `inert`, and a fallback that is run, not guessed |
| `test_alpha599_narration_kept.py` | 11 | The narrator used to be silenced by an internal refusal |
| `test_alpha59_combat_hp_header.py` | 18 | Alpha 5.9: HP противников виден и в ответе движка, и в повествовании мастера |
| `test_alpha600_entity_death.py` | 14 | Нулевое состояние существ: один владелец, односторонний переход, честный контекст |
| `test_alpha601_engine_first.py` | 14 | Alpha 6.1 — движок делает больше, модель зовут реже |
| `test_alpha630_kill_xp.py` | 9 | Alpha 6.3.0: опыт за победу над существом, на которое герой напал первым |
| `test_alpha631_civilian_xp.py` | 14 | Alpha 6.3.1: гражданский тариф за мирного NPC без класса угрозы |
| `test_alpha632_eval_truncated.py` | 9 | Alpha 6.3.2: вторая попытка извлечения и честный отчёт eval |
| `test_alpha633_access.py` | 12 | Alpha 6.3.3: закрытый контур доступа — коды приглашения, robots/noindex, лимиты аккаунта |
| `test_alpha633_inv6_guards.py` | 4 | Alpha 6.3.3: охранные проверки INV-6 («патч без цитаты не применяется») под тестом |
| `test_alpha633_state_fuzz.py` | 8 | Alpha 6.3.3: фаззинг переходов состояния — hp, life_state, инвентарь |
| `test_alpha634_civilian_consequences.py` | 21 | Alpha 6.3.4: последствия убийства мирных NPC — свидетели и репутация |
| `test_alpha635_legacy_civilians.py` | 27 | Alpha 6.3.5: старые сохранения — мирный NPC, которому движок до 6.3.1 поставил normal |
| `test_alpha636_workflows.py` | 18 | Alpha 6.3.6: CI — .github/workflows/agent-review.yml и tests.yml |
| `test_alpha637_word_forms.py` | 22 | Alpha 6.3.7: русские словоформы в парсерах engine/quests.py и engine/economy.py |
| `test_alpha638_party_delete.py` | 10 | Alpha 6.3.8: удаление партии — кнопкой 🗑 в окне «Сохранения» и командой DELETE /api/parties/<id> |
| `test_alpha640_death_save_server.py` | 26 | Alpha 6.4.0: один спасбросок от смерти — серверный |
| `test_alpha641_quest_accept.py` | 10 | Alpha 6.4.1: квесты — принятие по факту подтверждения, этапы из offered, списание предмета |
| `test_alpha642_inventory_world.py` | 32 | Alpha 6.4.2: инвентарь, энциклопедия, NPC и каталог |
| `test_alpha642_variants_shop.py` | 19 | Alpha 6.4.2: варианты из базы в конструкторе и на витрине торговцев |
| `test_alpha643_balance_long_play.py` | 10 | Alpha 6.4.3: баланс мелких существ и длинная партия (много ходов подряд) |
| `test_alpha644_armor_variants.py` | 33 | Alpha 6.4.4: варианты редкости и зачарования для доспехов и щитов |
| `test_alpha645_master_state.py` | 18 | Alpha 6.4.5: мастеру — актуальное состояние перед ответом |
| `test_alpha646_observability.py` | 21 | Alpha 6.4.6: покрытие — журнал токенов и служебные маршруты без модели |
| `test_alpha647_gunicorn_timeout.py` | 7 | Alpha 6.4.7: gunicorn — gthread и таймаут длиннее хода; голая команда, порт из PORT, живой прогон 2-секундного запроса |
| `test_alpha648_enchant_dice.py` | 18 | Alpha 6.4.8: чары оружия — свой кубик урона к основному и сумма бросков |
| `test_alpha650_story_mode.py` | 25 | Alpha 6.5.0: режимы истории — обычный, облегчённый и свободный; /skip-check и спасбросок без броска |
| `test_alpha700_engine_brief.py` | 20 | Alpha 7.0.0: сводка хода — движок сам читает рассказ (время, урон, монеты); флаг ENGINE_BRIEF |
| `test_alpha700_rules.py` | 12 | Alpha 7.0.0: числа мира в engine/rules.py и те же объекты в campaign и engine.combat |
| `test_alpha701_passive_rules.py` | 21 | Alpha 7.0.1: способности классов по D&D 5e (PHB 2014) — Боевой стиль Воина, Защита без доспехов Монаха, мастерство только за владение |
| `test_alpha702_content_mode.py` | 41 | Alpha 7.0.2: режим содержания 18+ — согласие с дисклеймером, редакция, запрет дельты, промпт |
| `test_campaign.py` | 18 | campaign.py: проверки и кости, урон и лечение, отдых и траты, дыхание дракона |
| `test_dynamic_world.py` | 15 | протокол динамического мира: границы чанков, битый/усечённый/null-ответ, защищённые поля |
| `test_effects.py` | 13 | эффекты: урон и лечение без мутации, смерть не отменяется лечением, дубли и знаки hp |
| `test_inline_integration.py` | 87 | Core route/SQLite integration with a fake model (no external API calls). If Flask/OpenAI are unavailable, minimal import stubs are used, not HTTP tests |
| `test_npc_identity.py` | 25 | NPC identity: namesakes, titled names and grammatical forms must not multiply entities |
| `test_party_store.py` | 6 | party_store: владельцы и персонажи независимы, рестарт, идемпотентный коммит, гонки вкладок |
| `test_readme_single.py` | 4 | Один README: заметки о выпусках — только в README.txt, не россыпью файлов |

## Где что искать

  * бой, урон, hp, смерть — `test_alpha5.py`, `test_alpha51.py`, `test_alpha55_defense.py`,
    `test_alpha56_evidence.py`, `test_alpha57_hp_evidence.py`, `test_alpha58_enemy_hp.py`,
    `test_alpha59_combat_hp_header.py`, `test_alpha546_death.py`, `test_alpha547_choices.py`,
    `test_alpha600_entity_death.py`, `test_alpha630_kill_xp.py`, `test_alpha631_civilian_xp.py`,
    `test_alpha634_civilian_consequences.py`, `test_alpha635_legacy_civilians.py`,
    `test_alpha640_death_save_server.py`, `test_effects.py`;
  * инвентарь, экономика, ремёсла — `test_alpha4.py`, `test_alpha411.py`, `test_alpha412.py`,
    `test_alpha592_inventory_economy.py`, `test_alpha642_inventory_world.py`,
    `test_alpha642_variants_shop.py`, `test_alpha644_armor_variants.py`, `test_alpha648_enchant_dice.py`;
  * квесты, мир, NPC — `test_alpha41.py`, `test_alpha601_engine_first.py`, `test_campaign.py`,
    `test_dynamic_world.py`, `test_npc_identity.py`, `test_alpha641_quest_accept.py`;
  * состояние, ход, протокол — `test_alpha54_runtime.py`, `test_alpha594_per_field_delta.py`,
    `test_alpha595_nested_rejections.py`, `test_alpha596_repair.py`,
    `test_alpha597_inert_and_format.py`, `test_alpha598_parser_and_schema.py`,
    `test_alpha599_narration_kept.py`, `test_alpha633_state_fuzz.py`,
    `test_alpha645_master_state.py`, `test_alpha650_story_mode.py`, `test_alpha700_engine_brief.py`,
    `test_inline_integration.py`;
  * классы и правила персонажа — `test_alpha700_rules.py`, `test_alpha701_passive_rules.py`;
  * сервер, доступ, партии, сохранения — `test_alpha53_provider.py`, `test_alpha633_access.py`,
    `test_alpha638_party_delete.py`, `test_alpha640_death_save_server.py`,
    `test_alpha646_observability.py`, `test_party_store.py`;
  * eval и его защита — `test_alpha53_eval.py`, `test_alpha593_eval_baseline.py`,
    `test_alpha632_eval_truncated.py`;
  * инфраструктура и мета-правила — `test_agent_tools.py`, `test_readme_single.py`,
    `test_alpha633_inv6_guards.py`, `test_alpha636_workflows.py`, `test_alpha647_gunicorn_timeout.py`;
  * режим содержания 18+ — `test_alpha702_content_mode.py`.

## Как устроены отдельные файлы

  * `test_alpha754_static_app_js.py` — новый в 7.5.4: 6 тестов на вынос скрипта страницы в
    static/app.js — в шаблоне нет inline-скрипта, один <script src="/static/app.js">, скрипт
    на месте (2892 строки) и без Jinja, /static/app.js отдаётся клиенту; семь старых тестов
    читают шаблон и скрипт вместе.
  * `test_alpha761_trait_threat_and_find_sum.py` — новый в 7.6.1: 15 тестов на черту «threat», суммирование находки по предложениям и регистр улики.
  * `test_alpha762_structured_events.py` — новый в 7.6.2: 35 тестов на структурированные события (`engine/game_events.py`), матрицу синонимичных формулировок одной находки, авторитет события над текстом и измерение расхождений «реплика ↔ лист».
  * `test_alpha763_hp_events_and_gap_report.py` — новый в 7.6.3: 37 тестов на HP-события (`hp_lose`/`hp_gain`, старшинство броска/отдыха/события/текста, отсутствие двойного счёта), расхождения по предметам, опыту и HP (`narrative_gap_log`), сводку `gap_summary` и CLI `tools/gap_report.py`.
  * `test_alpha764_hp_targets_and_item_handoff.py` — новый в 7.6.4: 46 тестов на HP-события с целью-существом и max_hp-видами (`target` — ID или {kind,name}), максимум HP героя, отказы и старшинство броска, отсутствие двойного счёта с эффектами, обратное расхождение «реплика вручила — в листе нет» по `world_item_names` (записи-предметы, прилавки, награды квестов).
  * `test_alpha765_profile_from_hp_event_and_narrated_items.py` — новый в 7.6.5: 31 тест на боевой профиль по HP-событию (существо без HP — по классу угрозы: civilian/minor/явный threat, HP без потолка, выбитые из строя и предметы без профиля) и на имена вручённых предметов из реплики (`handed_item_names`: глагол получения, оборот владения, цитата; монеты, опыт, урон, отрицание и условные фразы отсечены; дедупликация с листом и реестром по `same_item`).
  * `test_alpha766_daily_limit_optional.py` — новый в 7.6.6: 14 тестов на необязательный дневной лимит ИИ (без пределов счётчики пишутся, но ход не блокируется; 0/отрицательное — без предела; заданный предел по-прежнему блокирует и откатывает транзакцию; `limit_from_env` и сборка `API_BUDGET` в app.py).
  * `test_alpha767_hide_gap_lines.py` — новый в 7.6.7: 16 тестов на то, что служебная сверка «реплика ↔ лист» (`Расхождение: …` по монетам, предметам, опыту и HP, `Сверка: …` по числу HP) остаётся в журнале движка (`narrative_gap_log`, `damage_log`, `tools/gap_report.py`) и не попадает в подтверждённый результат хода, а старая история не отдаётся с этими строками ни снимком, ни страницей `/api/parties/<id>/history`.
  * `test_alpha769_quest_report_alias.py` — новый в 7.6.9: 9 тестов на участника этапа по псевдониму из карточки NPC (`_npc_condition_matches`, `entity_names`): «Торговец пряностями» в условии и «Борин» в списке существ; квест «Крысы в подвале» закрывается целиком.
  * `test_alpha768_quests_and_trade_fixes.py` — новый в 7.6.8: 21 тест на этапы квеста и сделку по сказанному мастером: визит в место (сцена — источник правды, отказ не засчитывается), доклад без «что …» и при устаревшей локации в карточке NPC или неизвестной роли, победа и опыт за неё в свободном режиме (`newly_dead`), покупка с платой и сдачей (`change_price`), выкуп с «за» и порядком «предмет → глагол».
  * `test_alpha760_master_refusals.py`, `test_alpha760_verb_lexicon.py` — новые в 7.6.0 (2 файла, 24 теста):
    мастер видит отказы прошлого хода (`turn_refusals`, не дольше одного хода, до 4 строк по 120 знаков),
    один словарь глаголов на движок (`VERBS`), формы «нашёл/нашла/сгрёб/подобрала/вручила» в регулярках,
    третье лицо и «брал» в `RECEIVE` не входят.
  * `test_alpha759_coin_find.py` — новый в 7.5.9: 15 тестов на находку монет (приход по реплике
    без `resource_events.wallet`, глаголы взятия, отказ в журнале, охрана от выдуманного прихода).
  * `test_alpha758_*.py` — новые в 7.5.8 (3 файла, 40 тестов): резерв под ответ и финальная проверка
    контекста, обязательства и события по id сущности, стенд с потоками, копии по времени, quick_check
    и откат на целую копию; ещё 6 проверок 7.5.8 — в `tests/js/app_logic.test.cjs` (связка карточки NPC
    с обязательствами).
  * `test_alpha757_hardening.py` — новый в 7.5.7: 27 тестов на память по id сущности, сроки
    обязательств и закреплённые события, TTL резерва хода, копии базы и версию схемы, слот
    владельца, повтор после сбоя провайдера, потоки gunicorn и вкладки отношений, долгов и урона;
    ещё один тест 7.5.7 — в `test_alpha751_web_views.py` (вторая вкладка получает 429).
  * `test_alpha756_history_window.py`, `test_alpha756_memory.py` — новые в 7.5.6 (2 файла, 53 теста):
    окно истории и постраничная выдача, постоянная память событий, обещания и долги, память отношений NPC,
    кэш подготовки состояния и потолок контекста по токенам.
  * `test_alpha755_*.py` — новые в 7.5.5 (6 файлов, 195 тестов): static_js (версия скрипта,
    node-проверки, CI), build_release (инструмент сборки выпуска), coverage_campaign,
    coverage_state, coverage_eval, coverage_app (добор ветвей отказа до покрытия 94%).
  * `tests/js/app_logic.test.cjs` — новый в 7.5.5: 29 проверок чистых функций static/app.js
    в node (weaponDamageText, applyStatePatch, режимы, formatCoins, стихии).
  * `tools/build_release.py` — новый в 7.5.5: манифест и zip выпуска одной командой.
  * `test_alpha7410_rolls_module.py` — обновлён в 7.5.0: проверка «в app.py нет правил
    кубиков, есть resolve_roll(» смотрит в web/chat.py — туда переехало тело /api/roll;
  * `test_alpha751_web_views.py` — новый в 7.5.1: 60 тестов на вьюхи web/ — страницы
    (/api/health, /api/diag, /api/presence, /) и ход (/api/roll, /api/chat, /api/state);
    web/pages.py и web/chat.py — 100% покрытия.
  * `test_alpha753_agent_tools.py` — новый в 7.5.3: 90 тестов на tools/agent/* — invariants
    (разбор diff, края скана, CLI), mutate (замена токена, кандидаты, раннер, прогон мутанта,
    CLI), repro (ход через apply_state, реплей фикстуры, сравнение отпечатков, CLI),
    reviewer (обрезка, разбор JSON, dry-run, ключ и модель, HTTP-ошибка) и run (collect,
    markdown, коды возврата, вердикт LLM);
  * `test_alpha753_coverage_gaps.py` — новый в 7.5.3: 64 теста на хвосты quests (отказы формата,
    слияние, отказ от поручения, apply_quest_events), state (слияние списков, команды проверки,
    трата заряда умения) и turns (пропуск проверки, лист персонажа);
  * `test_alpha752_web_saves_parties.py` — новый в 7.5.2: 25 тестов на web/saves.py, web/parties.py и
    web/_host.py — ветки отказа, чужая версия партии, повтор запроса, отказ хранилища; весь web/ — 100%.
  * `test_alpha752_coverage_gaps.py` — новый в 7.5.2: 48 тестов на непокрытые ветки — rolls (kh/kl,
    контроль, выстрел с чаром), rewards (достижения, условные награды, предметы в инвентарь), state
    (_apply_level_upgrade целиком, normalize_note, _budgeted_dialogue), clock, memory, core.
  * `test_alpha7435_turn_hotpath.py` — новый в 7.4.35: 41 тест горячего пути хода —
    stream_narration (очередь, создание героя, обрыв, повтор, дельта) и commit_party_turn
    (инлайн-дельта, откат на извлечение, идемпотентность, мёртвый герой);
  * `test_alpha7435_repo_hygiene.py` — новый в 7.4.35: 5 тестов уборки — в корне нет
    *.patch и старых отчётов, манифест один, app_revision и sha256 файлов сходятся с деревом;
  * `test_alpha702_content_mode.py` — новый в 7.0.2: режим содержания 18+ — нормализация и
    согласие (редакция дисклеймера), промпт рассказчика, запрет дельты, HTTP и разметка;
  * `test_alpha701_passive_rules.py` — новый в 7.0.1: пассивные способности классов и правило
    бонусов навыков сверены с D&D 5e (PHB 2014) — Ки = уровень, кара и канал со 2 ур.,
    2 ячейки у мага, 1 у колдуна на коротком отдыхе, мастерство только за владение;
  * `test_alpha700_engine_brief.py` — новый в 7.0.0: сводка хода (engine/brief.py) —
    время, урон герою и монеты из прозы; флаг ENGINE_BRIEF снимает протокол дельты и
    второй вызов модели;
  * `test_alpha700_rules.py` — новый в 7.0.0: числа мира в engine/rules.py, копии в
    campaign и engine.combat — те же объекты, ни одно число не сдвинулось;
  * `test_alpha647_gunicorn_timeout.py` — новый в 6.4.7: настройки gunicorn из
    gunicorn.conf.py (gthread, threads 8, timeout 780, порт из PORT), согласие Procfile и
    railway.json и живой прогон: запрос на 2 с под таймаутом 1 с отвечает 200 у gthread
    и гибнет у sync-воркера;
  * `test_alpha646_observability.py` — новый в 6.4.6: журнал токенов, панель
    `/admin/tokens`, каталоги режимов смерти, партии, сохранения и `CiGuardsTest`
    (порог покрытия, шаги CI, конфиг ruff, чистота `ruff check .`);
  * `test_alpha636_workflows.py` — проверяет сам workflow: шаги, порог, отсутствие
    отключённых проверок;
  * `test_alpha633_inv6_guards.py` — охраняет инвариант «патч без цитаты не применяется»;
  * `test_readme_single.py` — правило одного README: разделы только в `README.txt`,
    верхний раздел — текущий выпуск.
