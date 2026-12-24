"""Turn-local associative retrieval. Only existing records can be returned.

Graph: query -> facts -> unique entity -> confirmed facts. No links are
written to a save. Notes are leaves and cannot assert ownership or knowledge.
"""
import re
from collections import defaultdict
from functools import lru_cache

from engine.morph import word_stem
from campaign import facts_context, notes_context
from engine.world import entity_names, records, life_state, TERMINAL_LIFE

# Prefixes recognize inflected forms. A category is a search hint, never a fact.
TOPICS = (
    "ранен рану рана раны залеч лечен вылеч исцел лекар аптек бинт перевяз целител снадоб",
    "голод поесть перекус съест пищ еда хлеб паек пайк провиз трактир",
    "заперт замок замк отпер ключ отмыч взлом засов",
    "темно темн ноч фонар факел светиль свеч",
    "краж украл преступ свидетел страж розыск улик",
    "торг куплю покуп продам цен лавк монет плат",
    "дожд ливен ливн гряз укрыт промок",
    "погиб умер смерт могил похорон наследств",
    "дракон логов огнедыш",
)
PREFIXES = {p: i for i, group in enumerate(TOPICS) for p in group.split()}
STOP = set("это как где кто что про при его она они мне уже или был было есть еще себя тебя меня него нее хочу могу здесь этот".split())


@lru_cache(maxsize=4096)
def classify(word):
    return word_stem(word), next((PREFIXES[word[:n]] for n in range(3, min(len(word), 11)+1)
                                  if word[:n] in PREFIXES), None)


def terms(value):
    words, topics = set(), set()
    for word in re.findall(r"[а-яa-z]{3,}", value.casefold().replace("ё", "е")):
        if word in STOP:
            continue
        stem, topic = classify(word)
        words.add(stem)
        if topic is not None:
            topics.add(topic)
    return words, topics


def rows(value):
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def fields(row, keys):
    return " ".join(v[:600] for k in keys if isinstance(v := row.get(k), str))


def recall(state, query):
    """Return scores by record identity, scoped to this request only."""
    facts, notes = rows(state.get("facts")), rows(state.get("notes"))
    entities = records(state)
    targets, topics = terms(query)
    scores, links, index = {}, defaultdict(set), defaultdict(set)
    names = defaultdict(set)
    live = {}
    for e in entities:
        for name in entity_names(e):
            key = frozenset(terms(name[:160])[0])
            if key:
                names[key].add(e["id"])
        if life_state(e) not in TERMINAL_LIFE:
            live[e["id"]] = e
    for key, ids in names.items():
        if len(ids) == 1:
            for term in key:
                index[term].add(key)

    def references(words):
        for term in words:
            for name in index.get(term, ()):
                if name <= words:
                    uid = next(iter(names[name]))
                    if uid in live:
                        yield uid

    def match(words, categories):
        return 6 * len(words & targets) + 3 * len(categories & topics)

    seeds = set(references(targets))
    direct = set(seeds)
    scene = state.get("scene") or {}
    # Reconnect an indirect question ("а где он?") to the scene and scheduled events.
    nearby = set()
    if isinstance(scene, dict):
        people = scene.get("participants")
        for person in people[:12] if isinstance(people, list) else ():
            if isinstance(person, str):
                nearby.update(references(terms(person[:160])[0]))
                if person in live:
                    nearby.add(person)
    event_words = set()
    for event in rows(state.get("agenda"))[-24:]:
        if event.get("status") == "scheduled":
            event_words.update(terms(fields(event, ("actor", "subject", "title")))[0])
    for quest in rows(state.get("quests"))[-24:]:
        if quest.get("status") == "active":
            event_words.update(terms(fields(quest, ("name", "reward_condition")))[0])
    event_words -= targets
    for f in facts:
        if f.get("status") == "resolved":
            continue
        words, cats = terms(fields(f, ("subject", "detail", "holder", "location")))
        scores[id(f)] = match(words, cats)
        if f.get("status") != "confirmed":
            continue
        uid = f.get("holder_id")
        if isinstance(uid, str) and uid in live:
            links[id(f)].add(uid)
        # A supplied identifier takes precedence over a possibly shared name.
        if uid:
            words = terms(fields(f, ("subject", "detail", "location")))[0]
        links[id(f)].update(references(words))
        if links[id(f)] & nearby:
            scores[id(f)] += 2
        if words & event_words:
            scores[id(f)] += 1
    # Limit fan-out. A similar fact can be retrieved but cannot start a causal chain.
    for f in sorted(reversed(facts), key=lambda r: scores.get(id(r), 0), reverse=True)[:4]:
        if f.get("status") == "confirmed" and scores.get(id(f), 0) >= 6:
            seeds.update(sorted(links.get(id(f), ()))[:3])
    # Directly named actors take precedence over neighbours and unrelated recent records.
    for uid, entity in live.items():
        words, cats = terms(fields(entity, ("name", "description", "role")))
        scores[id(entity)] = match(words, cats) + 5 * (uid in seeds)
    for f in facts:
        if seeds.intersection(links.get(id(f), ())):
            scores[id(f)] += 7 if direct.intersection(links[id(f)]) else 4
    for n in notes:
        words, cats = terms(fields(n, ("title", "content")))
        scores[id(n)] = match(words, cats) + 2 * bool(seeds.intersection(references(words)))
    return scores


def select_memory(state, query):
    scores = recall(state, query)
    facts = rows(state.get("facts"))
    notes = rows(state.get("notes"))
    # Keep baseline priority for witnessed actions and a recent tail even on a miss.
    baseline = facts_context(facts, query)
    anchors = [f for f in baseline if f.get("kind") == "npc_action"][:4]
    def ranked(items):
        return sorted((r for r in reversed(items) if scores.get(id(r), 0)),
                      key=lambda r: scores[id(r)], reverse=True)

    def distinct(items, limit):
        result = []
        for item in items:
            if item not in result:
                result.append(item)
                if len(result) == limit:
                    break
        return result

    # Do not let a large group of matches push the most recent two events out.
    selected = distinct(anchors + ranked(facts)[:6] + facts[-2:][::-1] + baseline[:4], 12)
    journal = distinct(ranked(notes)[:4] + notes_context(notes, query)[:1] + notes[-1:], 5)
    return selected, journal, scores
