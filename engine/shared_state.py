# -*- coding: utf-8 -*-
"""Alpha 7.8.0: общие для воркеров слоты, присутствие и память сводки — в SQLite.

До 7.8.0 LLM_SEM, _OWNER_SLOTS, _visitors и _SUMMARY_STATE жили в памяти процесса.
Из-за этого gunicorn мог работать только с одним воркером (workers = 1): второй
удвоил бы лимит обращений к модели и лимит присутствия, а редеплой терял слоты и
посетителей.

Теперь те же величины лежат в saves/shared_state.sqlite3 (WAL, busy_timeout):

  * LlmSemaphore — счётчик занятых слотов модели: всего не больше limit;
  * OwnerSlots   — один активный ход мастера на владельца;
  * PresenceMap  — словарь посетителей с тем же интерфейсом, что и dict;
  * SummaryStore — свёрнутая память сводки по сессии.

У каждого слота есть срок жизни (ttl): воркер, убитый на середине хода, не держит
слот вечно — запись старше ttl считается брошенной и удаляется при следующем
захвате.
"""
import sqlite3
import threading
import time
from collections.abc import MutableMapping
from contextlib import closing
from uuid import uuid4

from time import monotonic, sleep


def _connect(path):
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=5000")
    return db


def _init(path, statements):
    with closing(_connect(path)) as db:
        for statement in statements:
            db.execute(statement)


class LlmSemaphore:
    """Семафор обращений к модели, общий для процессов (таблица llm_slot).

    Интерфейс — как у threading.BoundedSemaphore: acquire(timeout=...) -> bool,
    release() без аргументов. Токен, выданный acquire, помнит поток (thread-local
    стек), поэтому release() освобождает ровно свой слот.
    """

    def __init__(self, path, limit, ttl):
        self.path = str(path)
        self.limit = max(1, int(limit))
        self.ttl = float(ttl)
        self._local = threading.local()
        _init(self.path, ["CREATE TABLE IF NOT EXISTS llm_slot ("
                          "token TEXT PRIMARY KEY, acquired_at REAL NOT NULL)"])

    def _stack(self):
        stack = getattr(self._local, "tokens", None)
        if stack is None:
            stack = self._local.tokens = []
        return stack

    def _try_acquire(self):
        token = uuid4().hex
        now = time.time()
        with closing(_connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM llm_slot WHERE acquired_at < ?", (now - self.ttl,))
                busy = db.execute("SELECT COUNT(*) FROM llm_slot").fetchone()[0]
                if busy < self.limit:
                    db.execute("INSERT INTO llm_slot(token, acquired_at) VALUES (?, ?)", (token, now))
                    db.execute("COMMIT")
                    return token
                db.execute("ROLLBACK")
                return None
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def acquire_token(self, timeout=None):
        """Ждать свободный слот до timeout секунд (None — сколько угодно). Вернуть токен или None."""
        deadline = monotonic() + (float("inf") if timeout is None else max(0.0, float(timeout)))
        while True:
            token = self._try_acquire()
            if token:
                return token
            remaining = deadline - monotonic()
            if remaining <= 0:
                return None
            sleep(min(0.05, remaining))

    def acquire(self, timeout=None, blocking=True):
        """Как у BoundedSemaphore: True — слот получен, False — не дождались."""
        if blocking is False:
            token = self._try_acquire()
        else:
            token = self.acquire_token(timeout)
        if token is None:
            return False
        self._stack().append(token)
        return True

    def release(self):
        stack = self._stack()
        token = stack.pop() if stack else None
        if token:
            self.release_token(token)

    def release_token(self, token):
        if not token:
            return
        with closing(_connect(self.path)) as db:
            db.execute("DELETE FROM llm_slot WHERE token = ?", (token,))

    def busy(self):
        with closing(_connect(self.path)) as db:
            return db.execute("SELECT COUNT(*) FROM llm_slot").fetchone()[0]


class OwnerSlots:
    """Один активный ход мастера на владельца (таблица owner_slot)."""

    def __init__(self, path, ttl):
        self.path = str(path)
        self.ttl = float(ttl)
        _init(self.path, ["CREATE TABLE IF NOT EXISTS owner_slot ("
                          "owner TEXT PRIMARY KEY, acquired_at REAL NOT NULL)"])

    def acquire(self, owner):
        if not owner:
            return True
        now = time.time()
        with closing(_connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM owner_slot WHERE acquired_at < ?", (now - self.ttl,))
                cursor = db.execute(
                    "INSERT OR IGNORE INTO owner_slot(owner, acquired_at) VALUES (?, ?)", (owner, now))
                acquired = cursor.rowcount == 1
                db.execute("COMMIT")
                return acquired
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def release(self, owner):
        if not owner:
            return
        with closing(_connect(self.path)) as db:
            db.execute("DELETE FROM owner_slot WHERE owner = ?", (owner,))


class PresenceMap(MutableMapping):
    """Словарь посетителей поверх SQLite; значения — объекты-фабрики (обычно _Visitor).

    Поддерживает тот же интерфейс, что dict: get/set/del/items/values/len/iter,
    clear/update, сравнение с dict. Внутри `transaction()` все операции идут одной
    IMMEDIATE-транзакцией — так проверка лимита присутствия атомарна и между
    процессами.
    """

    def __init__(self, path, factory):
        self.path = str(path)
        self._factory = factory
        self._local = threading.local()
        _init(self.path, ["CREATE TABLE IF NOT EXISTS visitor ("
                          "id TEXT PRIMARY KEY, last_seen REAL NOT NULL, last_chat REAL, "
                          "active_chats INTEGER NOT NULL DEFAULT 0)"])

    def _db(self):
        db = getattr(self._local, "db", None)
        return db if db is not None else _connect(self.path)

    def transaction(self):
        return _PresenceTransaction(self)

    def __getitem__(self, key):
        db = self._db()
        row = db.execute("SELECT last_seen, last_chat, active_chats FROM visitor WHERE id = ?",
                         (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        return self._factory(row[0], row[1], row[2])

    def __setitem__(self, key, visitor):
        db = self._db()
        db.execute("INSERT INTO visitor(id, last_seen, last_chat, active_chats) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen, "
                   "last_chat=excluded.last_chat, active_chats=excluded.active_chats",
                   (key, visitor.last_seen, visitor.last_chat, int(visitor.active_chats)))

    def __delitem__(self, key):
        db = self._db()
        cursor = db.execute("DELETE FROM visitor WHERE id = ?", (key,))
        if cursor.rowcount == 0:
            raise KeyError(key)

    def __iter__(self):
        db = self._db()
        return iter([row[0] for row in db.execute("SELECT id FROM visitor").fetchall()])

    def __len__(self):
        return self._db().execute("SELECT COUNT(*) FROM visitor").fetchone()[0]

    def __contains__(self, key):
        return self._db().execute("SELECT 1 FROM visitor WHERE id = ?", (key,)).fetchone() is not None

    def items(self):
        rows = self._db().execute(
            "SELECT id, last_seen, last_chat, active_chats FROM visitor").fetchall()
        return [(row[0], self._factory(row[1], row[2], row[3])) for row in rows]

    def values(self):
        return [value for _, value in self.items()]

    def clear(self):
        self._db().execute("DELETE FROM visitor")

    def update(self, other):
        for key, visitor in dict(other).items():
            self[key] = visitor

    def __eq__(self, other):
        if isinstance(other, dict):
            return dict(self.items()) == other
        if isinstance(other, PresenceMap):
            return dict(self.items()) == dict(other.items())
        return NotImplemented


class _PresenceTransaction:
    """BEGIN IMMEDIATE на время блока; откат при исключении."""

    def __init__(self, mapping):
        self.mapping = mapping

    def __enter__(self):
        db = _connect(self.mapping.path)
        db.execute("BEGIN IMMEDIATE")
        self.mapping._local.db = db
        return self.mapping

    def __exit__(self, exc_type, exc, tb):
        db = self.mapping._local.db
        self.mapping._local.db = None
        try:
            db.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            db.close()
        return False


class SummaryStore(MutableMapping):
    """Свёрнутая память сводки по сессии: sid -> {"text", "folded"}."""

    def __init__(self, path):
        self.path = str(path)
        _init(self.path, ["CREATE TABLE IF NOT EXISTS summary ("
                          "sid TEXT PRIMARY KEY, text TEXT NOT NULL, folded INTEGER NOT NULL, "
                          "updated_at REAL NOT NULL)"])

    def __getitem__(self, sid):
        with closing(_connect(self.path)) as db:
            row = db.execute("SELECT text, folded FROM summary WHERE sid = ?", (sid,)).fetchone()
        if row is None:
            raise KeyError(sid)
        return {"text": row[0], "folded": row[1]}

    def __setitem__(self, sid, value):
        with closing(_connect(self.path)) as db:
            db.execute("INSERT INTO summary(sid, text, folded, updated_at) VALUES (?, ?, ?, ?) "
                       "ON CONFLICT(sid) DO UPDATE SET text=excluded.text, folded=excluded.folded, "
                       "updated_at=excluded.updated_at",
                       (sid, value.get("text", ""), int(value.get("folded", 0) or 0), time.time()))

    def __delitem__(self, sid):
        with closing(_connect(self.path)) as db:
            cursor = db.execute("DELETE FROM summary WHERE sid = ?", (sid,))
        if cursor.rowcount == 0:
            raise KeyError(sid)

    def __iter__(self):
        with closing(_connect(self.path)) as db:
            return iter([row[0] for row in db.execute("SELECT sid FROM summary ORDER BY updated_at")])

    def __len__(self):
        with closing(_connect(self.path)) as db:
            return db.execute("SELECT COUNT(*) FROM summary").fetchone()[0]

    def __contains__(self, sid):
        with closing(_connect(self.path)) as db:
            return db.execute("SELECT 1 FROM summary WHERE sid = ?", (sid,)).fetchone() is not None

    def get(self, sid, default=None):
        try:
            return self[sid]
        except KeyError:
            return default

    def evict(self, max_sessions):
        """Оставить не больше max_sessions записей: удаляем самые старые."""
        if max_sessions is None or max_sessions < 0:
            return
        with closing(_connect(self.path)) as db:
            db.execute("DELETE FROM summary WHERE sid IN (SELECT sid FROM summary ORDER BY updated_at "
                       "LIMIT MAX(0, (SELECT COUNT(*) FROM summary) - ?))", (int(max_sessions),))
