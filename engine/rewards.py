"""Server XP for verified noncombat achievements."""
import re
from hashlib import sha256
from uuid import uuid4

from engine import game_events
from engine.combat import award_victory
from engine.core import TERMINAL_LIFE, life_state
from engine.economy import COINS, coin_mentions, wallet
from engine.morph import verb2, verb_families, verb_past
from engine.quests import quest_name, quest_steps_open
from engine.turn_protocol import grounded_event


ACHIEVEMENT_XP = {"decisive_clue": 15, "serious_obstacle": 75,
                  "hard_obstacle": 200, "epic_obstacle": 500}
OBSTACLE = re.compile(
    r"\b(?:ловуш\w*|пожар\w*|обвал\w*|пропаст\w*|затоп\w*|заложник\w*|"
    r"пленник\w*|катастроф\w*|разрушен\w*|спасен\w*|спасён\w*)\b", re.I,
)
RESOLVED = re.compile(
    r"\b(?:спас\w*|обезвредил\w*|обезвреж\w*|остановил\w*|предотврат\w*|"
    r"вывел\w*|выводишь|освободил\w*|освобождаешь|преодолел\w*)\b", re.I,
)
UNRESOLVED = re.compile(r"\b(?:не|если|возможно|якобы|можно|мог\w*)\b", re.I)
CLUE = re.compile(r"\b(?:улик\w*|доказательств\w*|доказыва\w*|разгад\w*|"
                  r"раскрыва\w*|тайн\w*|виновни\w*|похитител\w*)\b", re.I)


def saved_keys(values):
    return list(dict.fromkeys(value for value in values if isinstance(value, str))) if isinstance(values, list) else []


def apply_achievement(state, proposals, previous_facts, reply, result):
    """Credit at most one achievement per turn, keyed by an existing game record."""
    recorded = saved_keys(state.get("xp_event_ids"))
    state["xp_event_ids"] = recorded
    if not isinstance(proposals, list):
        return

    facts = {row["id"]: row for row in state["facts"] if row.get("status") == "confirmed"}
    known = {row.get("id") for row in previous_facts if isinstance(row, dict) and row.get("status") == "confirmed"}
    check = (result or {}).get("check") or {}
    for proposal in proposals[:4]:
        if not isinstance(proposal, dict):
            continue
        evidence = proposal.get("evidence")
        if not isinstance(evidence, str) or not 12 <= len(evidence.strip()) <= 340:
            continue
        evidence = evidence.strip()
        if evidence not in reply or UNRESOLVED.search(evidence):
            continue
        kind = proposal.get("kind")
        source = proposal.get("source_id")
        if not isinstance(source, str) or not source:
            continue
        if kind == "decisive_clue":
            fact = facts.get(source)
            if not fact or source in known or fact.get("detail") != evidence or not CLUE.search(evidence):
                continue
            # Use the confirmed discovery as a second key even if the model renames the fact.
            normalized = " ".join(evidence.casefold().split())
            story_key = "clue:" + sha256(normalized.encode()).hexdigest()
        elif kind == "obstacle":
            dc = check.get("dc")
            if (source != check.get("id") or check.get("kind") != "check" or (result or {}).get("success") is not True
                    or type(dc) is not int or dc < 12 or not RESOLVED.search(evidence)
                    or not OBSTACLE.search(evidence + " " + str(check.get("description", "")))):
                continue
            kind = "epic_obstacle" if dc >= 25 else "hard_obstacle" if dc >= 18 else "serious_obstacle"
            story_key = "obstacle:" + sha256(evidence.casefold().encode()).hexdigest()
        else:
            continue
        event_key = ("check:" if kind.endswith("_obstacle") else "fact:") + source
        if event_key in recorded or story_key in recorded:
            continue
        state["xp"] += ACHIEVEMENT_XP[kind]
        recorded.extend((event_key, story_key))
        return


def engine_confirmed(quest):
    """Alpha 7.7.4: все этапы квеста подтверждены движком (каждый этап `done`).

    Такой квест уже доказан состоянием мира: этап закрывается только по
    событиям реплики/предметам/смерти, а не по пересказу. Его награду решает
    движок, а не поле `reward_outcomes`: модель, которая называет условия
    «другими» или говорит «условия не выполнены», больше не отбирает награду.
    """
    if not isinstance(quest, dict) or not quest.get("event_driven"):
        return False
    stages = quest.get("stages")
    return (isinstance(stages, list) and bool(stages)
            and all(isinstance(stage, dict) and stage.get("done") is True for stage in stages))


def _apply_conditional_rewards(merged, newly_completed, outcomes, latest):
    changes = {}
    controlled = any(quest.get("reward_condition") and not engine_confirmed(quest)
                     for quest in newly_completed.values())
    quests = {quest.get("id"): quest for quest in merged["quests"]
              if isinstance(quest.get("id"), str) and quest.get("reward_condition")
              and not engine_confirmed(quest)}
    for event in outcomes if isinstance(outcomes, list) else []:
        if not isinstance(event, dict) or not isinstance(event.get("id"), str):
            continue
        quest = quests.get(event["id"])
        if not quest or quest.get("status") != "completed" or quest_steps_open(quest):
            continue
        controlled = True
        if quest.get("reward_status") in ("paid", "denied"):
            continue
        outcome = event.get("outcome")
        if outcome not in ("met", "unmet") or not grounded_event(event.get("evidence"), latest):
            continue
        quest["reward_status"] = "paid" if outcome == "met" else "denied"
        quest["reward_evidence"] = event["evidence"]
        rewards = quest.get("rewards")
        if outcome == "met" and isinstance(rewards, dict):
            for key in ("xp", "gold", "silver", "copper"):
                amount = rewards.get(key)
                if type(amount) is int and amount > 0:
                    changes[key] = changes.get(key, 0) + amount
    return changes, controlled

# Alpha 7.5.9: находка в прозе — это не только «находишь». Герой забирает монеты со стола,
# берёт их из кошеля, подбирает с пола, сгребает горсть. Раньше такие реплики не считались
# находкой: _ground_resource_edits приход принимал, а settle_rewards возвращал старый баланс —
# в тексте герой забрал двадцать серебряных, в кошельке их не было. Награда-выплата («отсчитывает
# тебе десять серебряных») находкой не считается: её объявляет контракт квеста, а не проза.
FIND_VERB = re.compile(
    r"\b(?:" + "|".join((
        # 2-е лицо настоящего: «находишь», «подбираешь», «берёшь», «сгребаешь».
        verb_families("находить", "подбирать", "забирать", "брать", "сгребать", "снимать",
                      "вытряхивать", form=verb2),
        # прошедшее: «нашёл», «нашла», «забрал», «взял», «сгрёб». Будущее
        # («найдёшь», «возьмёшь») сюда не входит: находка — это случившееся.
        verb_families("найти", "подобрать", "забрать", "взять", "сгрести", "снимать",
                      "вытряхивать", form=verb_past),
    )) + r")\b", re.I
)
# Гипотеза, условие и обещание находкой не считаются: «если найдёшь», «награда — монеты».
FIND_NEGATION = re.compile(r"\b(?:не|если|мог\w*|награду|награда)\b", re.I)


def _reward_contract(merged, currency, amount, paid, paid_ids):
    """Квест, чей контракт обещает ровно эту награду и ещё не оплачен.

    Нужен, чтобы выплата в прозе закрывала контракт, а не платила дважды: при
    завершении квеста оплаченный id уже стоит в paid_ids.
    """
    for quest in merged.get("quests") or []:
        if not isinstance(quest, dict) or quest.get("status") not in ("active", "offered", "completed"):
            continue
        if quest.get("reward_status") in ("paid", "denied"):
            continue
        rewards = quest.get("rewards")
        if not isinstance(rewards, dict) or rewards.get(currency) != amount:
            continue
        quest_id = quest.get("id")
        if isinstance(quest_id, str) and quest_id in paid_ids:
            continue
        if quest_name(quest) in paid:
            continue
        return quest
    return None


def _reward_paid(merged, currency, amount, paid, paid_ids):
    """Квест с таким же контрактом уже оплачен: проза не должна платить по нему ещё раз."""
    for quest in merged.get("quests") or []:
        if not isinstance(quest, dict):
            continue
        rewards = quest.get("rewards")
        if not isinstance(rewards, dict) or rewards.get(currency) != amount:
            continue
        quest_id = quest.get("id")
        if (quest.get("reward_status") in ("paid", "denied")
                or (isinstance(quest_id, str) and quest_id in paid_ids)
                or quest_name(quest) in paid):
            return True
    return False


def settle_rewards(merged, current, old_quests, *, outcomes, latest, achievements, result,
                   npc_outcome, letter_rejected, new_character, wallet_evidence, coin_rejected=(),
                   event_owned=(), kills=()):
    # Ordinary rewards use the already recorded quest contract.
    merged["xp"] = max(0, int(current.get("xp", 0) or 0))
    paid = set(saved_keys(current.get("quest_xp_awards")))
    paid_ids = set(saved_keys(current.get("quest_xp_paid_ids")))
    old_completed = {quest.get("id") or quest_name(quest) for quest in old_quests
                     if isinstance(quest, dict) and quest.get("status") == "completed"}
    newly_completed = {
        quest.get("id") or quest_name(quest): quest for quest in merged["quests"]
        if (quest.get("id") or quest_name(quest)) not in old_completed
        and quest.get("status") == "completed" and not quest_steps_open(quest)
    }
    quest_awards, controls_wallet = _apply_conditional_rewards(
        merged, newly_completed, outcomes, latest,
    )
    # Alpha 7.7.4: квест закрыт движком (все этапы done), но награда осталась
    # pending/denied со старой версии — начисляется сейчас, один раз.
    # Награда не ждёт пересказа модели: «условия были другие» её не отбирает.
    due = list(newly_completed.values())
    due.extend(quest for quest in merged["quests"]
               if isinstance(quest, dict) and quest.get("status") == "completed"
               and quest.get("reward_condition") and engine_confirmed(quest)
               and quest.get("reward_status") != "paid")
    for quest in due:
        reward = quest.get("rewards")
        quest_id = quest.get("id")
        name = quest_name(quest)
        confirmed = engine_confirmed(quest)
        # Alpha 7.7.4: квест с подтверждёнными движком этапами платится сам, даже если
        # модель прислала reward_condition и «unmet». Награда не ждёт пересказа модели.
        if (quest.get("reward_condition") and not confirmed) or not isinstance(reward, dict) \
                or (quest_id in paid_ids if isinstance(quest_id, str) else name in paid):
            continue
        if confirmed and quest.get("reward_condition"):
            quest["reward_status"] = "paid"
            quest["reward_evidence"] = "этапы квеста подтверждены движком"
        for currency in (*COINS, "xp"):
            amount = reward.get(currency)
            if type(amount) is int and amount > 0:
                quest_awards[currency] = quest_awards.get(currency, 0) + amount
        paid.add(name)
        if isinstance(quest_id, str):
            paid_ids.add(quest_id)
    # Alpha 7.7.1: награда, уже вручённая в прозе. «Отсчитывает тебе 5 золотых за
    # выполненное поручение», «передаёт тебе 5 золотых монет, как и было оговорено»,
    # «получаешь 25 опыта за задание» — герой получил своё, и лист обязан это показать.
    # Раньше такая фраза оставалась только расхождением в журнале: в рассказе золото
    # есть, в листе нет. Если сумма совпадает с контрактом квеста, контракт закрывается
    # (reward_status = paid, id — в paid_ids) и второй раз награда не придёт.
    # Обещание («дам», «получишь», «Награда — 5 золотых») и находка сюда не попадают.
    contract_awards = dict(quest_awards)
    narrated_log = []
    narrated = (game_events.narrated_rewards(latest)
                if not (new_character or letter_rejected) else {"coins": {}, "xp": 0})
    for currency in (*COINS, "xp"):
        amount = narrated["xp"] if currency == "xp" else narrated["coins"].get(currency, 0)
        if amount <= 0 or quest_awards.get(currency) or currency in set(event_owned or ()):
            continue
        contract = _reward_contract(merged, currency, amount, paid, paid_ids)
        if contract is None:
            # Сумма совпадает с уже оплаченным контрактом — деньги пришли бы второй раз.
            # Свободная выплата («подарок», «чаевые») контракту не принадлежит и проходит ниже.
            if _reward_paid(merged, currency, amount, paid, paid_ids):
                continue
        else:
            contract["reward_status"] = "paid"
            contract["reward_evidence"] = "награда вручена в прозе"
            quest_id = contract.get("id")
            if isinstance(quest_id, str):
                paid_ids.add(quest_id)
            paid.add(quest_name(contract))
        quest_awards[currency] = quest_awards.get(currency, 0) + amount
        narrated_log.append(f"Событие: награда вручена в прозе — {currency} +{amount}")
    merged["xp"] += quest_awards.get("xp", 0)
    # Combat XP: any creature killed by the hero's own blow pays by its threat class — whether
    # it attacked first or the hero started the fight. Before, narrative damage paid only for a
    # prior hostile, so a hero who attacked first could never grow from his own kills.
    prior_entities = {entry.get("id"): entry for entry in current.get("world_entities") or []
                      if isinstance(entry, dict)}
    victims = []
    if npc_outcome and npc_outcome["hp_before"] > 0 and npc_outcome["hp_after"] == 0:
        victims.append(npc_outcome["id"])
    # Свободный режим: существо погибает от рассказа. Раньше награду получал только
    # подписанный урон по карточке, поэтому в свободном режиме опыт за победы был нулевым.
    victims.extend(entry.get("id") for entry in kills or ()
                   if isinstance(entry, dict) and entry.get("id") not in victims)
    for victim in victims:
        prior_target = prior_entities.get(victim)
        target = next((entry for entry in merged["world_entities"]
                       if isinstance(entry, dict) and entry.get("id") == victim), None)
        # Alpha 7.7.2: существо могло появиться в листе уже мёртвым (мастер описал схватку одной
        # репликой) — опыта за победу оно всё равно стоит.
        if target and (prior_target or life_state(target) in TERMINAL_LIFE):
            award_victory(merged, target)
    achievements_allowed = not (new_character or letter_rejected or newly_completed or contract_awards)
    apply_achievement(merged, achievements if achievements_allowed else None, current.get("facts") or [], latest, result)
    # Purchases and exchanges already changed current. Outside them, a matched
    # coin find may add money; narration cannot directly credit a reward.
    found_coins = []
    # Alpha 7.5.9: находку ищем в самой реплике — цитата мастера больше не единственный вход.
    # Раньше сканировалась только resource_events.wallet, а её модель шлёт не всегда: приход
    # отбрасывался молча, и следующий ход уверенно говорил «у тебя их нет».
    # Но если цитата прислана, она должна находку подтверждать: «ты не находишь монеты» отменяет
    # приход, даже когда в прозе что-то блеснуло.
    evidence_given = isinstance(wallet_evidence, str) and bool(wallet_evidence.strip())
    trusted = (not evidence_given
               or (grounded_event(wallet_evidence, latest)
                   and not FIND_NEGATION.search(wallet_evidence)))
    if trusted:
        for clause in re.split(r"[.!?;\n]+", latest or ""):
            if FIND_VERB.search(clause) and not FIND_NEGATION.search(clause):
                found_coins.extend(coin_mentions(clause))
    for currency, balance in wallet(current).items():
        proposed = merged.get(currency)
        proposed = proposed if type(proposed) is int else balance
        award = quest_awards.get(currency, 0)
        if new_character:
            continue
        if currency in set(event_owned or ()):
            # Alpha 7.6.2: кошелёк по этой валюте посчитан из events — движок уже
            # сложил приход и расход и не спрашивает текст. Сверху только награда
            # контракта квеста: она приходит не из реплики.
            merged[currency] = max(0, proposed) + award
            continue
        # Alpha 7.6.1: находка суммируется по всем предложениям реплики («6 см из кошелька,
        # 8 см из сундука») и засчитывается, даже если новой суммы в листе нет: промпт
        # обещает мастеру, что находку достаточно назвать в реплике с точной суммой.
        found = sum(amount for coin, amount in found_coins if coin == currency)
        if currency in set(coin_rejected or ()):
            found = 0  # мастер назвал сумму, и она не сошлась с репликой — не угадываем
        if letter_rejected or controls_wallet or newly_completed or award:
            # Прибавку движок не подтверждает: награду объявляет контракт квеста, а не проза.
            # Но списание сохраняем — иначе оплата на ходу завершения квеста возвращалась
            # игроку, и «передал деньги за товар» снова расходилось с кошельком.
            merged[currency] = min(proposed, balance) + award
        elif proposed > balance and proposed - balance != found:
            merged[currency] = balance
        elif proposed == balance and found:
            merged[currency] = balance + found
        else:
            merged[currency] = proposed
    # Предметная награда: список названий в rewards. Раньше он только показывался в
    # контексте мастера, а в инвентарь попадал лишь по милости модели.
    item_rewards = []
    for quest in due:
        condition = quest.get("reward_condition")
        if condition and quest.get("reward_status") != "paid":
            continue
        reward = quest.get("rewards")
        names = reward if isinstance(reward, list) else (
            reward.get("items") if isinstance(reward, dict) else None)
        for name in names if isinstance(names, list) else []:
            if isinstance(name, str) and name.strip():
                item_rewards.append(" ".join(name.split())[:90])
    if item_rewards and isinstance(merged.get("inventory"), list):
        owned = {" ".join(str(item.get("name") if isinstance(item, dict) else item).casefold().split())
                 for item in merged["inventory"]}
        for name in item_rewards:
            key = " ".join(name.casefold().split())
            if key in owned:
                continue
            merged["inventory"].append({"id": uuid4().hex, "name": name, "quantity": 1})
            owned.add(key)
    merged["quest_xp_awards"] = sorted(paid)
    merged["quest_xp_paid_ids"] = sorted(paid_ids)
    return narrated_log


# Кривая уровней: XP, с которого начинается уровень. Уровни 2–10 — как были
# (контракт alpha 5.3.2). Дальше вместо ровного «+5000 за уровень» — растущая
# ступень: 3200, 3600, ... 6800 (арифметическая прогрессия, +400 за ступень).
# Сумма та же, что была у плоского хвоста: 50 000 XP на десять уровней, поэтому
# 20-й уровень стоит там же — 62 000 XP, — а ступени больше не равны.
LEVEL_THRESHOLDS = {
    2: 100, 3: 250, 4: 500, 5: 1000, 6: 2000,
    7: 3500, 8: 5500, 9: 8000, 10: 12000,
    11: 15200, 12: 18800, 13: 22800, 14: 27200, 15: 32000,
    16: 37200, 17: 42800, 18: 48800, 19: 55200, 20: 62000,
}
MAX_LEVEL = max(LEVEL_THRESHOLDS)


def level_for_xp(xp):
    level = 1
    for target, threshold in LEVEL_THRESHOLDS.items():
        if xp >= threshold:
            level = target
    return level


def xp_threshold_for_level(level):
    """XP, с которого начинается следующий уровень.

    На потолке (20) следующего уровня нет: xp_next — порог самого 20-го, и
    полоса опыта на максимуме полная. Раньше здесь жило правило «+5000»,
    которое на 20-м уровне отдавало 67 000 — порог несуществующего 21-го.
    """
    if level <= 1:
        return LEVEL_THRESHOLDS[2]
    if level < MAX_LEVEL:
        return LEVEL_THRESHOLDS[level + 1]
    return LEVEL_THRESHOLDS[MAX_LEVEL]
