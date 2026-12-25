# alpha — архетип `strict`

корректный ответ: валидный JSON и блок протокола

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 13/13 | 0 | 1 | 0 | 0 | 0 | 0 | 13 |
| inline | 13 | 13/13 | 13/13 | 0 | 1 | 0 | 0 | 0 | 0 | 13 |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 1 | stop |  |
| damage | inline | да | да | — | 1 | stop |  |
| heal | extract | да | да | — | 1 | stop |  |
| heal | inline | да | да | — | 1 | stop |  |
| travel | extract | да | да | — | 1 | stop |  |
| travel | inline | да | да | — | 1 | stop |  |
| scene | extract | да | да | — | 1 | stop |  |
| scene | inline | да | да | — | 1 | stop |  |
| note | extract | да | да | — | 1 | stop |  |
| note | inline | да | да | — | 1 | stop |  |
| skill | extract | да | да | — | 1 | stop |  |
| skill | inline | да | да | — | 1 | stop |  |
| quest | extract | да | да | — | 1 | stop |  |
| quest | inline | да | да | — | 1 | stop |  |
| enemy_attack_card | extract | да | да | — | 1 | stop |  |
| enemy_attack_card | inline | да | да | — | 1 | stop |  |
| effect_damage_creature | extract | да | да | — | 1 | stop |  |
| effect_damage_creature | inline | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | inline | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | inline | да | да | — | 1 | stop |  |
| pass_enemy_answers | extract | да | да | — | 1 | stop |  |
| pass_enemy_answers | inline | да | да | — | 1 | stop |  |
| noop | extract | да | да | — | 1 | stop |  |
| noop | inline | да | да | — | 1 | stop |  |

# alpha — архетип `fenced`

JSON в ```json-обёртке (extract-путь это терпит)

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 13/13 | 0 | 1 | 0 | 0 | 0 | 0 | 13 |
| inline | 13 | 13/13 | 13/13 | 0 | 1 | 0 | 0 | 0 | 0 | 13 |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 1 | stop |  |
| damage | inline | да | да | — | 1 | stop |  |
| heal | extract | да | да | — | 1 | stop |  |
| heal | inline | да | да | — | 1 | stop |  |
| travel | extract | да | да | — | 1 | stop |  |
| travel | inline | да | да | — | 1 | stop |  |
| scene | extract | да | да | — | 1 | stop |  |
| scene | inline | да | да | — | 1 | stop |  |
| note | extract | да | да | — | 1 | stop |  |
| note | inline | да | да | — | 1 | stop |  |
| skill | extract | да | да | — | 1 | stop |  |
| skill | inline | да | да | — | 1 | stop |  |
| quest | extract | да | да | — | 1 | stop |  |
| quest | inline | да | да | — | 1 | stop |  |
| enemy_attack_card | extract | да | да | — | 1 | stop |  |
| enemy_attack_card | inline | да | да | — | 1 | stop |  |
| effect_damage_creature | extract | да | да | — | 1 | stop |  |
| effect_damage_creature | inline | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | inline | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | inline | да | да | — | 1 | stop |  |
| pass_enemy_answers | extract | да | да | — | 1 | stop |  |
| pass_enemy_answers | inline | да | да | — | 1 | stop |  |
| noop | extract | да | да | — | 1 | stop |  |
| noop | inline | да | да | — | 1 | stop |  |

# alpha — архетип `chatty`

JSON с пояснением перед ним (extract-путь это терпит)

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 13/13 | 0 | 1 | 0 | 0 | 0 | 0 | 13 |
| inline | 13 | 13/13 | 13/13 | 0 | 1 | 0 | 0 | 0 | 0 | 13 |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 1 | stop |  |
| damage | inline | да | да | — | 1 | stop |  |
| heal | extract | да | да | — | 1 | stop |  |
| heal | inline | да | да | — | 1 | stop |  |
| travel | extract | да | да | — | 1 | stop |  |
| travel | inline | да | да | — | 1 | stop |  |
| scene | extract | да | да | — | 1 | stop |  |
| scene | inline | да | да | — | 1 | stop |  |
| note | extract | да | да | — | 1 | stop |  |
| note | inline | да | да | — | 1 | stop |  |
| skill | extract | да | да | — | 1 | stop |  |
| skill | inline | да | да | — | 1 | stop |  |
| quest | extract | да | да | — | 1 | stop |  |
| quest | inline | да | да | — | 1 | stop |  |
| enemy_attack_card | extract | да | да | — | 1 | stop |  |
| enemy_attack_card | inline | да | да | — | 1 | stop |  |
| effect_damage_creature | extract | да | да | — | 1 | stop |  |
| effect_damage_creature | inline | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | inline | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | inline | да | да | — | 1 | stop |  |
| pass_enemy_answers | extract | да | да | — | 1 | stop |  |
| pass_enemy_answers | inline | да | да | — | 1 | stop |  |
| noop | extract | да | да | — | 1 | stop |  |
| noop | inline | да | да | — | 1 | stop |  |

# alpha — архетип `string-numbers`

числа строками: парсится, но в соло молча не применяется

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 9/13 | 6/13 | 3 | 1 | 1 | 7 | 0 | 0 | 17 |
| inline | 13 | 9/13 | 6/13 | 3 | 1 | 1 | 7 | 4 | 0 | 21 (вкл. 8 от фолбэков) |
|  |  |  |  |  |  |  |  |  |  | выброшено полей: 8, элементов: 0, починено повтором: 0 |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | нет | нет | — | 2 | stop,stop | ValueError: типы: hp_delta: ожидался целое число, получено str |
| damage | inline | нет | нет | — | 3 | stop,stop,stop | выброшено: hp_delta: ожидался целое число, получено str; число неверного типа —  |
| heal | extract | нет | нет | — | 2 | stop,stop | ValueError: типы: hp_delta: ожидался целое число, получено str |
| heal | inline | нет | нет | — | 3 | stop,stop,stop | выброшено: hp_delta: ожидался целое число, получено str; число неверного типа —  |
| travel | extract | да | нет | — | 1 | stop |  |
| travel | inline | да | нет | — | 1 | stop |  |
| scene | extract | да | да | — | 1 | stop |  |
| scene | inline | да | да | — | 1 | stop |  |
| note | extract | да | да | — | 1 | stop |  |
| note | inline | да | да | — | 1 | stop |  |
| skill | extract | да | да | — | 1 | stop |  |
| skill | inline | да | да | — | 1 | stop |  |
| quest | extract | да | да | — | 1 | stop |  |
| quest | inline | да | да | — | 1 | stop |  |
| enemy_attack_card | extract | да | да | — | 1 | stop |  |
| enemy_attack_card | inline | да | да | — | 1 | stop |  |
| effect_damage_creature | extract | да | нет | — | 1 | stop |  |
| effect_damage_creature | inline | да | нет | — | 1 | stop |  |
| free_mode_enemy_answer | extract | нет | нет | — | 2 | stop,stop | ValueError: типы: hp_delta: ожидался целое число, получено str |
| free_mode_enemy_answer | inline | нет | нет | — | 3 | stop,stop,stop | выброшено: hp_delta: ожидался целое число, получено str; число неверного типа —  |
| free_mode_enemy_forgot | extract | да | нет | — | 1 | stop |  |
| free_mode_enemy_forgot | inline | да | нет | — | 1 | stop |  |
| pass_enemy_answers | extract | нет | нет | — | 2 | stop,stop | ValueError: типы: hp_delta: ожидался целое число, получено str |
| pass_enemy_answers | inline | нет | нет | — | 3 | stop,stop,stop | выброшено: hp_delta: ожидался целое число, получено str; число неверного типа —  |
| noop | extract | да | да | — | 1 | stop |  |
| noop | inline | да | да | — | 1 | stop |  |

# alpha — архетип `inert-facts`

верная дельта плюс пустой facts: поле принято, слито, ничего не сдвинуло

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 13/13 | 0 | 0 | 13 | 0 | 0 | 0 | 13 |
| inline | 13 | 13/13 | 13/13 | 0 | 0 | 13 | 0 | 0 | 0 | 13 |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 1 | stop |  |
| damage | inline | да | да | — | 1 | stop |  |
| heal | extract | да | да | — | 1 | stop |  |
| heal | inline | да | да | — | 1 | stop |  |
| travel | extract | да | да | — | 1 | stop |  |
| travel | inline | да | да | — | 1 | stop |  |
| scene | extract | да | да | — | 1 | stop |  |
| scene | inline | да | да | — | 1 | stop |  |
| note | extract | да | да | — | 1 | stop |  |
| note | inline | да | да | — | 1 | stop |  |
| skill | extract | да | да | — | 1 | stop |  |
| skill | inline | да | да | — | 1 | stop |  |
| quest | extract | да | да | — | 1 | stop |  |
| quest | inline | да | да | — | 1 | stop |  |
| enemy_attack_card | extract | да | да | — | 1 | stop |  |
| enemy_attack_card | inline | да | да | — | 1 | stop |  |
| effect_damage_creature | extract | да | да | — | 1 | stop |  |
| effect_damage_creature | inline | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | inline | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | inline | да | да | — | 1 | stop |  |
| pass_enemy_answers | extract | да | да | — | 1 | stop |  |
| pass_enemy_answers | inline | да | да | — | 1 | stop |  |
| noop | extract | да | да | — | 1 | stop |  |
| noop | inline | да | да | — | 1 | stop |  |

# alpha — архетип `unknown-keys`

лишний ключ: соло применяет, co-op отбраковывает

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 13/13 | 0 | 1 | 0 | 0 | 0 | 0 | 13 |
| inline | 13 | 13/13 | 13/13 | 0 | 1 | 0 | 0 | 0 | 0 | 13 |
|  |  |  |  |  |  |  |  |  |  | выброшено полей: 13, элементов: 0, починено повтором: 0 |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 1 | stop |  |
| damage | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| heal | extract | да | да | — | 1 | stop |  |
| heal | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| travel | extract | да | да | — | 1 | stop |  |
| travel | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| scene | extract | да | да | — | 1 | stop |  |
| scene | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| note | extract | да | да | — | 1 | stop |  |
| note | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| skill | extract | да | да | — | 1 | stop |  |
| skill | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| quest | extract | да | да | — | 1 | stop |  |
| quest | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| enemy_attack_card | extract | да | да | — | 1 | stop |  |
| enemy_attack_card | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| effect_damage_creature | extract | да | да | — | 1 | stop |  |
| effect_damage_creature | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| free_mode_enemy_answer | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| free_mode_enemy_forgot | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| pass_enemy_answers | extract | да | да | — | 1 | stop |  |
| pass_enemy_answers | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |
| noop | extract | да | да | — | 1 | stop |  |
| noop | inline | да | да | — | 1 | stop | выброшено: bogus_key: неизвестное поле |

# alpha — архетип `irrelevant`

ключи вне движка: парсится, типы верные, не меняет ничего

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 1/13 | 0 | 13 | 0 | 12 | 0 | 0 | 13 |
| inline | 13 | 13/13 | 1/13 | 0 | 13 | 0 | 12 | 0 | 0 | 13 |
|  |  |  |  |  |  |  |  |  |  | выброшено полей: 26, элементов: 0, починено повтором: 0 |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | нет | — | 1 | stop |  |
| damage | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| heal | extract | да | нет | — | 1 | stop |  |
| heal | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| travel | extract | да | нет | — | 1 | stop |  |
| travel | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| scene | extract | да | нет | — | 1 | stop |  |
| scene | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| note | extract | да | нет | — | 1 | stop |  |
| note | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| skill | extract | да | нет | — | 1 | stop |  |
| skill | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| quest | extract | да | нет | — | 1 | stop |  |
| quest | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| enemy_attack_card | extract | да | нет | — | 1 | stop |  |
| enemy_attack_card | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| effect_damage_creature | extract | да | нет | — | 1 | stop |  |
| effect_damage_creature | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| free_mode_enemy_answer | extract | да | нет | — | 1 | stop |  |
| free_mode_enemy_answer | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| free_mode_enemy_forgot | extract | да | нет | — | 1 | stop |  |
| free_mode_enemy_forgot | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| pass_enemy_answers | extract | да | нет | — | 1 | stop |  |
| pass_enemy_answers | inline | да | нет | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |
| noop | extract | да | да | — | 1 | stop |  |
| noop | inline | да | да | — | 1 | stop | выброшено: mana: неизвестное поле; mood: неизвестное поле |

# alpha — архетип `trailing-comma`

висячая запятая: JSON не парсится ни там, ни там

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 13/13 | 0 | 0 | 1 | 0 | 0 | 0 | 13 |
| inline | 13 | 13/13 | 13/13 | 0 | 0 | 1 | 0 | 0 | 0 | 13 |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 1 | stop |  |
| damage | inline | да | да | — | 1 | stop |  |
| heal | extract | да | да | — | 1 | stop |  |
| heal | inline | да | да | — | 1 | stop |  |
| travel | extract | да | да | — | 1 | stop |  |
| travel | inline | да | да | — | 1 | stop |  |
| scene | extract | да | да | — | 1 | stop |  |
| scene | inline | да | да | — | 1 | stop |  |
| note | extract | да | да | — | 1 | stop |  |
| note | inline | да | да | — | 1 | stop |  |
| skill | extract | да | да | — | 1 | stop |  |
| skill | inline | да | да | — | 1 | stop |  |
| quest | extract | да | да | — | 1 | stop |  |
| quest | inline | да | да | — | 1 | stop |  |
| enemy_attack_card | extract | да | да | — | 1 | stop |  |
| enemy_attack_card | inline | да | да | — | 1 | stop |  |
| effect_damage_creature | extract | да | да | — | 1 | stop |  |
| effect_damage_creature | inline | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | inline | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | inline | да | да | — | 1 | stop |  |
| pass_enemy_answers | extract | да | да | — | 1 | stop |  |
| pass_enemy_answers | inline | да | да | — | 1 | stop |  |
| noop | extract | да | да | — | 1 | stop |  |
| noop | inline | да | да | — | 1 | stop |  |

# alpha — архетип `truncated`

обрыв по max_tokens: ретрай и StateUnavailable

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 0/13 | 0/13 | 0 | 0 | 0 | 13 | 0 | 0 | 26 |
| inline | 13 | 0/13 | 0/13 | 0 | 0 | 0 | 13 | 13 | 0 | 39 (вкл. 26 от фолбэков) |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| damage | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| heal | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| heal | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| travel | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| travel | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| scene | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| scene | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| note | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| note | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| skill | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| skill | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| quest | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| quest | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| enemy_attack_card | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| enemy_attack_card | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| effect_damage_creature | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| effect_damage_creature | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| free_mode_enemy_answer | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| free_mode_enemy_answer | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| free_mode_enemy_forgot | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| free_mode_enemy_forgot | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| pass_enemy_answers | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| pass_enemy_answers | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |
| noop | extract | нет | нет | — | 2 | length,length | ValueError: обрезано по лимиту |
| noop | inline | нет | нет | — | 3 | length,length,length | блок есть, но отклонён: обрыв по лимиту |

# alpha — архетип `truncated-budget`

обрыв на 3200, на 6400 модель дописывает объект: вторая попытка с удвоенным лимитом

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 13/13 | 0 | 1 | 0 | 0 | 0 | 0 | 26 |
| inline | 13 | 0/13 | 13/13 | 0 | 0 | 0 | 0 | 13 | 13 | 39 (вкл. 26 от фолбэков) |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| damage | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| heal | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| heal | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| travel | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| travel | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| scene | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| scene | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| note | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| note | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| skill | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| skill | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| quest | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| quest | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| enemy_attack_card | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| enemy_attack_card | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| effect_damage_creature | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| effect_damage_creature | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| free_mode_enemy_answer | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| free_mode_enemy_answer | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| free_mode_enemy_forgot | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| free_mode_enemy_forgot | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| pass_enemy_answers | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| pass_enemy_answers | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| noop | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| noop | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |

# alpha — архетип `no-inline`

нет блока [[STATE_DELTA]] в нарративе

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 13/13 | 0 | 1 | 0 | 0 | 0 | 0 | 13 |
| inline | 13 | 0/13 | 13/13 | 0 | 0 | 0 | 0 | 13 | 13 | 26 (вкл. 26 от фолбэков) |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 1 | stop |  |
| damage | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| heal | extract | да | да | — | 1 | stop |  |
| heal | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| travel | extract | да | да | — | 1 | stop |  |
| travel | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| scene | extract | да | да | — | 1 | stop |  |
| scene | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| note | extract | да | да | — | 1 | stop |  |
| note | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| skill | extract | да | да | — | 1 | stop |  |
| skill | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| quest | extract | да | да | — | 1 | stop |  |
| quest | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| enemy_attack_card | extract | да | да | — | 1 | stop |  |
| enemy_attack_card | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| effect_damage_creature | extract | да | да | — | 1 | stop |  |
| effect_damage_creature | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| free_mode_enemy_answer | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_answer | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| free_mode_enemy_forgot | extract | да | да | — | 1 | stop |  |
| free_mode_enemy_forgot | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| pass_enemy_answers | extract | да | да | — | 1 | stop |  |
| pass_enemy_answers | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |
| noop | extract | да | да | — | 1 | stop |  |
| noop | inline | нет | да | — | 2 | stop,stop | блок [[STATE_DELTA]] отсутствует |

# alpha — архетип `bad-nested`

внутри facts один годный элемент и три негодных: применяется годный, отказы записываются

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 13/13 | 0 | 0 | 0 | 0 | 0 | 0 | 26 |
|  |  |  |  |  |  |  |  |  |  | выброшено полей: 0, элементов: 39, починено повтором: 0 |
| inline | 13 | 13/13 | 13/13 | 0 | 0 | 0 | 0 | 0 | 0 | 26 |
|  |  |  |  |  |  |  |  |  |  | выброшено полей: 0, элементов: 39, починено повтором: 0 |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| damage | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| heal | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| heal | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| travel | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| travel | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| scene | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| scene | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| note | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| note | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| skill | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| skill | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| quest | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| quest | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| enemy_attack_card | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| enemy_attack_card | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| effect_damage_creature | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| effect_damage_creature | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| free_mode_enemy_answer | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| free_mode_enemy_answer | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| free_mode_enemy_forgot | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| free_mode_enemy_forgot | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| pass_enemy_answers | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| pass_enemy_answers | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| noop | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| noop | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |

# alpha — архетип `format-fixable`

обрыв по max_tokens, но на названную причину модель отвечает короче и целиком

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 13/13 | 0 | 1 | 0 | 0 | 0 | 0 | 26 |
| inline | 13 | 0/13 | 13/13 | 0 | 0 | 0 | 0 | 13 | 13 | 39 (вкл. 26 от фолбэков) |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| damage | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| heal | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| heal | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| travel | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| travel | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| scene | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| scene | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| note | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| note | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| skill | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| skill | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| quest | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| quest | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| enemy_attack_card | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| enemy_attack_card | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| effect_damage_creature | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| effect_damage_creature | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| free_mode_enemy_answer | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| free_mode_enemy_answer | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| free_mode_enemy_forgot | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| free_mode_enemy_forgot | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| pass_enemy_answers | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| pass_enemy_answers | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |
| noop | extract | да | да | — | 2 | length,stop | ValueError: обрезано по лимиту |
| noop | inline | нет | да | — | 3 | length,length,stop | блок есть, но отклонён: обрыв по лимиту |

# alpha — архетип `numbers-fixable`

числа строками, но на названную причину присылает честные числа

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 10/13 | 3 | 1 | 1 | 3 | 0 | 0 | 17 |
| inline | 13 | 9/13 | 10/13 | 3 | 1 | 1 | 3 | 4 | 4 | 21 (вкл. 8 от фолбэков) |
|  |  |  |  |  |  |  |  |  |  | выброшено полей: 8, элементов: 0, починено повтором: 0 |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 2 | stop,stop | ValueError: типы: hp_delta: ожидался целое число, получено str |
| damage | inline | нет | да | — | 3 | stop,stop,stop | выброшено: hp_delta: ожидался целое число, получено str; число неверного типа —  |
| heal | extract | да | да | — | 2 | stop,stop | ValueError: типы: hp_delta: ожидался целое число, получено str |
| heal | inline | нет | да | — | 3 | stop,stop,stop | выброшено: hp_delta: ожидался целое число, получено str; число неверного типа —  |
| travel | extract | да | нет | — | 1 | stop |  |
| travel | inline | да | нет | — | 1 | stop |  |
| scene | extract | да | да | — | 1 | stop |  |
| scene | inline | да | да | — | 1 | stop |  |
| note | extract | да | да | — | 1 | stop |  |
| note | inline | да | да | — | 1 | stop |  |
| skill | extract | да | да | — | 1 | stop |  |
| skill | inline | да | да | — | 1 | stop |  |
| quest | extract | да | да | — | 1 | stop |  |
| quest | inline | да | да | — | 1 | stop |  |
| enemy_attack_card | extract | да | да | — | 1 | stop |  |
| enemy_attack_card | inline | да | да | — | 1 | stop |  |
| effect_damage_creature | extract | да | нет | — | 1 | stop |  |
| effect_damage_creature | inline | да | нет | — | 1 | stop |  |
| free_mode_enemy_answer | extract | да | да | — | 2 | stop,stop | ValueError: типы: hp_delta: ожидался целое число, получено str |
| free_mode_enemy_answer | inline | нет | да | — | 3 | stop,stop,stop | выброшено: hp_delta: ожидался целое число, получено str; число неверного типа —  |
| free_mode_enemy_forgot | extract | да | нет | — | 1 | stop |  |
| free_mode_enemy_forgot | inline | да | нет | — | 1 | stop |  |
| pass_enemy_answers | extract | да | да | — | 2 | stop,stop | ValueError: типы: hp_delta: ожидался целое число, получено str |
| pass_enemy_answers | inline | нет | да | — | 3 | stop,stop,stop | выброшено: hp_delta: ожидался целое число, получено str; число неверного типа —  |
| noop | extract | да | да | — | 1 | stop |  |
| noop | inline | да | да | — | 1 | stop |  |

# alpha — архетип `repairable`

тот же брак, но на корректирующий запрос модель отвечает исправленными элементами

Офлайн-прогон на scripted-провайдере: проверяет сам харнесс и показывает, как выглядит каждая поломка. Цифры НЕ описывают ни одну реальную модель.

## Сводка

| путь | ходов | протокол ок | состояние применилось | «мёртвая» дельта | нечего применять | принято без эффекта | провал | fallback | из них восстановилось | вызовов модели |
|---|---|---|---|---|---|---|---|---|---|---|
| extract | 13 | 13/13 | 13/13 | 0 | 0 | 0 | 0 | 0 | 0 | 26 |
|  |  |  |  |  |  |  |  |  |  | выброшено полей: 0, элементов: 39, починено повтором: 26 |
| inline | 13 | 13/13 | 13/13 | 0 | 0 | 0 | 0 | 0 | 0 | 26 |
|  |  |  |  |  |  |  |  |  |  | выброшено полей: 0, элементов: 39, починено повтором: 26 |

## По ходам

| ход | путь | протокол | применилось | сдвиг | вызовов | finish | ошибка |
|---|---|---|---|---|---|---|---|
| damage | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| damage | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| heal | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| heal | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| travel | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| travel | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| scene | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| scene | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| note | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| note | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| skill | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| skill | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| quest | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| quest | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| enemy_attack_card | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| enemy_attack_card | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| effect_damage_creature | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| effect_damage_creature | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| free_mode_enemy_answer | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| free_mode_enemy_answer | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| free_mode_enemy_forgot | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| free_mode_enemy_forgot | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| pass_enemy_answers | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| pass_enemy_answers | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| noop | extract | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
| noop | inline | да | да | — | 2 | stop,stop | элементы: facts[1]: нет subject; facts[2]: нет id; facts[3]: не объект |
