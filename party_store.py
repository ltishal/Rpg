"""Private game saves and revision-checked turns, stored on the Railway volume."""

import json
import os
import sqlite3
import time as _time_module
from contextlib import closing, contextmanager
from pathlib import Path
from time import time

from engine.death import (END, NEW_LIFE, REWIND, REWIND_LIMIT,
                          REWIND_SILENCE, death_choice_pending, is_finished,
                          resolve, rewinds_left)
from engine.content_mode import CONSENT_REQUIRED, MATURE, consent_record, normalize_content_mode
from engine.history import HISTORY_BATCH, dialogue_chars, window_start

# Alpha 7.5.7: незавершённый ход (резерв) живёт не дольше PENDING_TTL — после обрыва
# соединения или перезапуска он не блокирует партию навсегда.
PENDING_TTL = float(os.getenv("PARTY_PENDING_TTL", "900"))
# Версия структуры базы (PRAGMA user_version). Миграции идут при каждом старте и идемпотентны.
SCHEMA_VERSION = 2
# Копия базы раз в BACKUP_EVERY подтверждённых ходов, но не чаще BACKUP_EVERY_SECONDS:
# на быстром стенде 50 000 ходов давали 500 полных копий за 4 минуты. Хранятся BACKUP_KEEP последних.
BACKUP_EVERY = max(1, int(os.getenv("PARTY_BACKUP_EVERY", "100")))
BACKUP_EVERY_SECONDS = max(1.0, float(os.getenv("PARTY_BACKUP_SECONDS", "600")))
BACKUP_KEEP = max(1, int(os.getenv("PARTY_BACKUP_KEEP", "5")))


class PartyMissing(Exception):
    pass


class PartyConflict(Exception):
    pass


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class PartyStore:
    def __init__(self, path):
        self.path = path
        self._commits = 0
        self._last_backup = None
        # Alpha 7.5.8: итог PRAGMA quick_check после initialize(): «ok» — база цела.
        self.integrity = ""

    def initialize(self):
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            db.executescript("""
                CREATE TABLE IF NOT EXISTS party (
                    id TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 0,
                    state TEXT NOT NULL,
                    history TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    folded INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS party_owner_update
                    ON party(owner, updated_at DESC);
                CREATE TABLE IF NOT EXISTS party_turn (
                    party_id TEXT NOT NULL REFERENCES party(id) ON DELETE CASCADE,
                    id TEXT NOT NULL,
                    base_revision INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    reply TEXT NOT NULL,
                    committed_revision INTEGER,
                    staged_at REAL,
                    PRIMARY KEY(party_id, id)
                );
                CREATE INDEX IF NOT EXISTS party_turn_revision
                    ON party_turn(party_id, committed_revision);
                CREATE UNIQUE INDEX IF NOT EXISTS party_pending_turn
                    ON party_turn(party_id, base_revision) WHERE committed_revision IS NULL;
                CREATE TABLE IF NOT EXISTS party_message (
                    party_id TEXT NOT NULL REFERENCES party(id) ON DELETE CASCADE,
                    seq INTEGER NOT NULL,
                    message TEXT NOT NULL,
                    chars INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(party_id, seq)
                );
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(party_turn)")}
            if version < SCHEMA_VERSION and db.execute("SELECT 1 FROM party LIMIT 1").fetchone():
                # Копия до миграции: старая база остаётся в backups, даже если ALTER пойдёт не так.
                try:
                    self.backup(suffix="-pre-migration")
                except (OSError, sqlite3.Error):
                    pass
            with db:
                if "action_chars" not in columns:
                    db.execute("ALTER TABLE party_turn ADD COLUMN action_chars INTEGER")
                if "reply_chars" not in columns:
                    db.execute("ALTER TABLE party_turn ADD COLUMN reply_chars INTEGER")
                if "staged_at" not in columns:
                    db.execute("ALTER TABLE party_turn ADD COLUMN staged_at REAL")
                self._migrate_history(db)
                db.execute("PRAGMA user_version = %d" % SCHEMA_VERSION)
        # Alpha 7.5.8: quick_check на старте. Битый файл не должен молча жить
        # до первого хода — сразу видно в логе и в [boot].
        self.integrity = self._quick_check(self.path)

    @staticmethod
    def _quick_check(path):
        """PRAGMA quick_check по файлу: «ok» — база цела; иначе — что сломано."""
        if not Path(path).exists():
            return "ok"
        try:
            with closing(sqlite3.connect(path)) as db:
                row = db.execute("PRAGMA quick_check").fetchone()
        except sqlite3.Error as exc:
            return "%s: %s" % (type(exc).__name__, exc)
        return row[0] if row else ""

    def backup(self, directory=None, keep=None, suffix=""):
        """Копия базы через sqlite3 backup API; хранит keep последних копий.

        Копии лежат рядом с базой в backups/ — том Railway сам не версионируется.
        """
        keep = BACKUP_KEEP if keep is None else max(1, int(keep))
        folder = Path(directory) if directory is not None else Path(self.path).parent / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        stem = Path(self.path).stem
        stamp = _time_module.strftime("%Y%m%d-%H%M%S", _time_module.gmtime())
        target = folder / ("%s-%s%s.sqlite3" % (stem, stamp, suffix))
        if target.exists():
            # Alpha 7.5.8: две копии в одну секунду — разные имена, а не перезапись одной.
            target = folder / ("%s-%s-%d%s.sqlite3" % (stem, stamp, 0, suffix))
            counter = 0
            while target.exists():
                counter += 1
                target = folder / ("%s-%s-%d%s.sqlite3" % (stem, stamp, counter, suffix))
        with closing(self._connect()) as source, closing(sqlite3.connect(target)) as copy:
            source.backup(copy)
        # Alpha 7.5.8: копия проверяется до того, как её увидят; битая — удаляется.
        status = self._quick_check(target)
        if status != "ok":
            try:
                target.unlink()
            except OSError:
                pass
            raise sqlite3.DatabaseError("копия не прошла quick_check: %s" % status)
        for old in sorted(folder.glob("%s-*.sqlite3" % stem))[:-keep]:
            try:
                old.unlink()
            except OSError:
                pass
        return target

    def integrity_check(self):
        """PRAGMA quick_check: «ok» — база цела; иная строка — что именно сломано."""
        self.integrity = self._quick_check(self.path)
        return self.integrity

    def latest_backup(self, directory=None):
        """Самая свежая целая копия из backups/ (или None)."""
        folder = Path(directory) if directory is not None else Path(self.path).parent / "backups"
        stem = Path(self.path).stem
        for candidate in sorted(folder.glob("%s-*.sqlite3" % stem), reverse=True):
            if self._quick_check(candidate) == "ok":
                return candidate
        return None

    def restore_latest(self, directory=None):
        """Откатиться на самую свежую целую копию, если сама база битая.

        Битый файл остаётся рядом как *.broken — не уничтожается. Возвращает путь
        копии, с которой восстановились, или None, если восстанавливаться не на что
        или база и так цела.
        """
        if self._quick_check(self.path) == "ok":
            return None
        source = self.latest_backup(directory)
        if source is None:
            return None
        broken = Path(str(self.path) + ".broken")
        try:
            if Path(self.path).exists():
                os.replace(self.path, broken)
            for tail in ("-wal", "-shm"):
                side = Path(str(self.path) + tail)
                if side.exists():
                    side.unlink()
        except OSError:
            pass
        try:
            with closing(sqlite3.connect(source)) as copy, closing(sqlite3.connect(self.path)) as target:
                copy.backup(target)
        except sqlite3.Error:
            return None
        self.integrity = self._quick_check(self.path)
        return source if self.integrity == "ok" else None

    def _after_commit(self):
        """Копия базы: каждые BACKUP_EVERY ходов, но не чаще раза в BACKUP_EVERY_SECONDS.

        Счётчик задаёт «когда пора посмотреть», время — «не пора ли ещё раз»:
        при быстрых ходах копия всё равно одна на интервал, а не на каждые сто ходов.
        """
        self._commits += 1
        if self._commits % BACKUP_EVERY:
            return
        now = _time_module.time()
        if self._last_backup is not None and now - self._last_backup < BACKUP_EVERY_SECONDS:
            return
        try:
            self.backup()
            self._last_backup = now
        except (OSError, sqlite3.Error):
            pass

    @staticmethod
    def _migrate_history(db):
        """Старые партии: базовые сообщения из JSON-колонки — в строки party_message.

        До 7.5.6 базовая история лежала одним JSON-полем party.history, и любой ход
        разбирал её целиком. После переноса поле пустое ('[]'), а реплики читаются
        построчно. Длины реплик у старых ходов считаются один раз при обновлении.
        """
        for row in db.execute("SELECT id, history FROM party WHERE history != '[]'").fetchall():
            try:
                messages = json.loads(row["history"])
            except ValueError:
                continue
            if not isinstance(messages, list):
                continue
            db.executemany("""INSERT OR REPLACE INTO party_message(party_id,seq,message,chars)
                              VALUES(?,?,?,?)""",
                           [(row["id"], seq, _encode(message), dialogue_chars(message))
                            for seq, message in enumerate(messages)])
            db.execute("UPDATE party SET history='[]' WHERE id=?", (row["id"],))
        rows = db.execute("""SELECT party_id, id, action, reply FROM party_turn
                             WHERE action_chars IS NULL OR reply_chars IS NULL""").fetchall()
        for row in rows:
            try:
                action, reply = json.loads(row["action"]), json.loads(row["reply"])
            except ValueError:
                continue
            db.execute("UPDATE party_turn SET action_chars=?,reply_chars=? WHERE party_id=? AND id=?",
                       (dialogue_chars(action), dialogue_chars(reply), row["party_id"], row["id"]))

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @contextmanager
    def _write(self):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _party(db, owner, party_id):
        row = db.execute("SELECT * FROM party WHERE id=? AND owner=?", (party_id, owner)).fetchone()
        if not row:
            raise PartyMissing("Партия не найдена в этом профиле браузера.")
        return row

    @staticmethod
    def _fresh(row):
        """Незавершённый ход, который ещё можно продолжить: не старше PENDING_TTL."""
        if row is None:
            return False
        staged_at = row["staged_at"]
        return staged_at is not None and _time_module.time() - staged_at <= PENDING_TTL

    @staticmethod
    def _pending(db, party):
        row = db.execute("""
            SELECT * FROM party_turn
            WHERE party_id=? AND base_revision=? AND committed_revision IS NULL
        """, (party["id"], party["revision"])).fetchone()
        if row is None or not PartyStore._fresh(row):
            return None
        return row

    @staticmethod
    def _expire_pending(db, party):
        """Снять зависшие ходы: после обрыва или перезапуска они не блокируют партию."""
        db.execute("""DELETE FROM party_turn WHERE party_id=? AND committed_revision IS NULL
                      AND (staged_at IS NULL OR staged_at < ?)""",
                   (party["id"], _time_module.time() - PENDING_TTL))

    @staticmethod
    def _unpack_turn(row):
        if row is None:
            return None
        return {"request_id": row["id"], "revision": row["base_revision"],
                "action": json.loads(row["action"]), "reply": json.loads(row["reply"]),
                "committed_revision": row["committed_revision"]}

    @staticmethod
    def _counts(db, party_id):
        """Сколько базовых сообщений и завершённых ходов — без чтения истории."""
        base = db.execute("SELECT COUNT(*) FROM party_message WHERE party_id=?",
                          (party_id,)).fetchone()[0]
        turns = db.execute("""SELECT COUNT(*) FROM party_turn WHERE party_id=?
                              AND committed_revision IS NOT NULL""", (party_id,)).fetchone()[0]
        return base, turns

    @staticmethod
    def _slice(db, party_id, start, end, base_count, turn_count):
        """Сообщения [start, end) из базы: только нужные строки, не вся история."""
        out = []
        if start < end and start < base_count:
            rows = db.execute("""SELECT message FROM party_message WHERE party_id=?
                                 AND seq>=? AND seq<? ORDER BY seq""",
                              (party_id, start, min(end, base_count))).fetchall()
            out.extend(json.loads(row["message"]) for row in rows)
        if end > base_count and turn_count:
            first = (start - base_count) // 2 if start > base_count else 0
            last = min(turn_count, (end - base_count + 1) // 2)
            if last > first:
                rows = db.execute("""SELECT action, reply FROM party_turn WHERE party_id=?
                                     AND committed_revision IS NOT NULL
                                     ORDER BY committed_revision LIMIT ? OFFSET ?""",
                                  (party_id, last - first, first)).fetchall()
                turns = []
                for row in rows:
                    turns.append(json.loads(row["action"]))
                    turns.append(json.loads(row["reply"]))
                offset = max(0, start - (base_count + 2 * first))
                need = end - max(start, base_count)
                out.extend(turns[offset:offset + need])
        return out

    @staticmethod
    def _chars(db, party_id, start, base_count, turn_count):
        """Длины реплик диалога [start, total) — числа без чтения текстов."""
        lengths = []
        if start < base_count:
            rows = db.execute("""SELECT chars FROM party_message WHERE party_id=?
                                 AND seq>=? ORDER BY seq""", (party_id, start)).fetchall()
            lengths.extend(row["chars"] for row in rows)
            first = 0
        else:
            first = (start - base_count) // 2
        if turn_count > first:
            rows = db.execute("""SELECT action_chars, reply_chars FROM party_turn WHERE party_id=?
                                 AND committed_revision IS NOT NULL
                                 ORDER BY committed_revision LIMIT ? OFFSET ?""",
                              (party_id, turn_count - first, first)).fetchall()
            turns = []
            for row in rows:
                turns.extend((row["action_chars"] or 0, row["reply_chars"] or 0))
            if start > base_count:
                turns = turns[(start - base_count) - 2 * first:]
            lengths.extend(turns)
        return lengths

    def _turn_start(self, db, row):
        """Начало окна истории для обычного хода: только числа, без чтения старых реплик."""
        base_count, turn_count = self._counts(db, row["id"])
        total = base_count + 2 * turn_count
        folded = row["folded"] if isinstance(row["folded"], int) else 0
        dialogue_total = total + 1
        floor = max(0, min(folded, dialogue_total - 3))
        start = ((floor + HISTORY_BATCH - 1) // HISTORY_BATCH) * HISTORY_BATCH
        if start >= dialogue_total:
            return total
        lengths = self._chars(db, row["id"], start, base_count, turn_count)
        return start + window_start(lengths, 0)

    def _window_snapshot(self, db, row):
        """Снимок с тем же окном, что видит мастер: history_start совпадает с ходом."""
        return self._snapshot(db, row, start=self._turn_start(db, row))

    def _snapshot(self, db, row, *, history=None, start=0, total=None):
        base_count, turn_count = self._counts(db, row["id"])
        if total is None:
            total = base_count + 2 * turn_count
        if history is None:
            history = self._slice(db, row["id"], start, total, base_count, turn_count)
        state = json.loads(row["state"])
        # Точка возврата — серверное дело: клиенту она нужна только флагом
        # «доступно», а копия состояния в каждом ответе — это удвоенный вес
        # при каждом ходе. В базе она остаётся, откат читает строку напрямую.
        state.pop("checkpoint", None)
        return {"id": row["id"], "revision": row["revision"], "state": state,
                "messages": history, "draft": self._unpack_turn(self._pending(db, row)),
                "memory": {"text": row["summary"], "folded": row["folded"]},
                "history_start": start, "history_total": total}

    def create(self, owner, party_id, state, messages, memory=None):
        memory = memory if isinstance(memory, dict) else {}
        text, folded = memory.get("text"), memory.get("folded")
        if (not isinstance(text, str) or type(folded) is not int or folded < 0
                or folded > sum(m.get("role") in ("user", "assistant") for m in messages)):
            text, folded = "", 0
        with self._write() as db:
            cursor = db.execute("""INSERT OR IGNORE INTO party(id,owner,state,history,updated_at,summary,folded)
                          VALUES(?,?,?,?,?,?,?)""",
                       (party_id, owner, _encode(state), "[]", time(), text[:8000], folded))
            if cursor.rowcount:
                # Базовая история — построчно: страница и окно читают только свои строки.
                db.executemany("""INSERT OR REPLACE INTO party_message(party_id,seq,message,chars)
                                  VALUES(?,?,?,?)""",
                               [(party_id, seq, _encode(message), dialogue_chars(message))
                                for seq, message in enumerate(messages)])
            return self._snapshot(db, self._party(db, owner, party_id))

    def get(self, owner, party_id, *, tail=None, window=False):
        """Снимок партии. tail — только последние N сообщений (окно) вместо всей истории.

        window=True — то же окно, что видит мастер на ходе (_turn_start): его начало
        совпадает с history_offset, и коммит попадает в быстрый путь «только пара».
        """
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            row = self._party(db, owner, party_id)
            start = 0
            if window:
                start = self._turn_start(db, row)
            elif tail is not None:
                base_count, turn_count = self._counts(db, row["id"])
                total = base_count + 2 * turn_count
                start = max(0, total - max(1, tail))
            return self._snapshot(db, row, start=start)

    def history_page(self, owner, party_id, *, before=None, limit=None):
        """Страница истории: последние limit сообщений до позиции before (не включая её).

        Возвращает только запрошенный кусок: start, end, total и has_more.
        """
        limit = limit if type(limit) is int and limit >= 1 else 40
        limit = min(limit, 200)
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            row = self._party(db, owner, party_id)
            base_count, turn_count = self._counts(db, row["id"])
            total = base_count + 2 * turn_count
            end = total if before is None else max(0, min(int(before), total))
            start = max(0, end - limit)
            messages = (self._slice(db, row["id"], start, end, base_count, turn_count)
                        if end > start else [])
            return {"messages": messages, "start": start, "end": end, "total": total,
                    "has_more": start > 0}

    def state_at(self, owner, party_id):
        """Ревизия и состояние без истории — база для диффа на проводе.

        Читает только две колонки: история ходов для сравнения не нужна.
        """
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            row = db.execute("SELECT revision, state FROM party WHERE id=? AND owner=?",
                             (party_id, owner)).fetchone()
        if not row:
            raise PartyMissing("Партия не найдена в этом профиле браузера.")
        state = json.loads(row["state"])
        state.pop("checkpoint", None)   # так же, как снимок отдаётся клиенту
        return row["revision"], state

    def list(self, owner):
        with closing(self._connect()) as db:
            rows = db.execute("""SELECT id, state, revision, updated_at FROM party
                                 WHERE owner=? ORDER BY updated_at DESC""", (owner,)).fetchall()
        result = []
        for row in rows:
            state = json.loads(row["state"])
            scene = state.get("scene")
            result.append({
                "id": row["id"], "name": state.get("name") or "Новая партия",
                "level": state.get("level"), "updated_at": row["updated_at"],
                "location": scene.get("location") if isinstance(scene, dict) else None,
            })
        return result

    def delete(self, owner, party_id):
        """Удалить партию целиком по команде игрока — чтобы освободить место под лимитом.

        Чужая партия неотличима от несуществующей: поиск идёт по паре (id, owner),
        и отсутствие строки даёт тот же PartyMissing, что и у get. Ходы удаляются
        явно, а не только каскадом по внешнему ключу: так не остаётся осиротевших
        строк party_turn, даже если соединение открыто без PRAGMA foreign_keys.
        Незавершённый ход (черновик) исчезает вместе с партией: вкладка, которая
        его держала, получит party_missing при попытке завершить.
        """
        with self._write() as db:
            self._party(db, owner, party_id)
            db.execute("DELETE FROM party_turn WHERE party_id=?", (party_id,))
            db.execute("DELETE FROM party_message WHERE party_id=?", (party_id,))
            db.execute("DELETE FROM party WHERE id=? AND owner=?", (party_id, owner))
        return {"ok": True, "id": party_id}

    def turn(self, owner, party_id, revision, turn_id):
        """Get the committed base and any previously generated copy of this turn.

        Обычный ход получает окно истории (последние реплики от свёрнутой части),
        а не всю историю: начало окна считается по длинам реплик в базе.
        """
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            row = self._party(db, owner, party_id)
            turn = db.execute("SELECT * FROM party_turn WHERE party_id=? AND id=?",
                              (party_id, turn_id)).fetchone()
            start = self._turn_start(db, row)
            if turn and turn["committed_revision"] is not None:
                return self._snapshot(db, row, start=start), self._unpack_turn(turn)
            self._check_revision(row, revision)
            pending = self._pending(db, row)
            if pending and pending["id"] != turn_id:
                raise PartyConflict("В партии уже есть незавершённый ход. Откройте её снова.")
            # Протухший (старше PENDING_TTL) резерв не отдаём как готовый ответ: клиент ждёт новый ход.
            return self._snapshot(db, row, start=start), self._unpack_turn(turn if self._fresh(turn) else None)

    @staticmethod
    def _check_revision(row, expected):
        if row["revision"] != expected:
            raise PartyConflict("В другой вкладке появилась новая версия партии. Откройте её снова.")

    def stage(self, owner, party_id, revision, turn_id, action, reply):
        with self._write() as db:
            party = self._party(db, owner, party_id)
            self._check_revision(party, revision)
            self._expire_pending(db, party)
            pending = self._pending(db, party)
            if pending:
                if pending["id"] != turn_id or pending["action"] != _encode(action):
                    raise PartyConflict("В партии уже есть другой незавершённый ход.")
                # Тот же ход повторно: продлеваем резерв, чтобы он не истёк посреди повтора.
                db.execute("UPDATE party_turn SET staged_at=? WHERE party_id=? AND id=?",
                           (_time_module.time(), party_id, turn_id))
                return self._unpack_turn(pending)
            db.execute("""INSERT INTO party_turn(party_id,id,base_revision,action,reply,
                                                 action_chars,reply_chars,staged_at)
                          VALUES(?,?,?,?,?,?,?,?)""",
                       (party_id, turn_id, revision, _encode(action), _encode(reply),
                        dialogue_chars(action), dialogue_chars(reply), _time_module.time()))
            return {"action": action, "reply": reply, "request_id": turn_id, "revision": revision}

    def commit(self, owner, party_id, revision, turn_id, state, reply, *, base_messages=None,
               history_start=None):
        with self._write() as db:
            party = self._party(db, owner, party_id)
            turn = db.execute("SELECT * FROM party_turn WHERE party_id=? AND id=?",
                              (party_id, turn_id)).fetchone()
            if turn and turn["committed_revision"] is not None:
                return self._snapshot(db, party)
            self._check_revision(party, revision)
            if not turn or turn["base_revision"] != revision:
                raise PartyConflict("Готовый ответ этого хода не найден.")
            next_revision = revision + 1
            db.execute("UPDATE party SET revision=?,state=?,updated_at=? WHERE id=?",
                       (next_revision, _encode(state), time(), party_id))
            db.execute("""UPDATE party_turn SET committed_revision=?,reply=?,reply_chars=?
                          WHERE party_id=? AND id=?""",
                       (next_revision, _encode(reply), dialogue_chars(reply), party_id, turn_id))
            # Reuse the server window read by turn(), only after checking owner,
            # revision and draft. Duplicate commits above still read the latest DB state.
            if base_messages is not None:
                start = history_start if type(history_start) is int and history_start >= 0 else 0
                history = base_messages + [json.loads(turn["action"]), reply]
                snapshot = self._snapshot(db, self._party(db, owner, party_id), history=history,
                                          start=start, total=start + len(history))
            else:
                snapshot = self._snapshot(db, self._party(db, owner, party_id))
        self._after_commit()
        return snapshot

    def discard(self, owner, party_id, revision, turn_id):
        with self._write() as db:
            party = self._party(db, owner, party_id)
            self._check_revision(party, revision)
            db.execute("""DELETE FROM party_turn WHERE party_id=? AND id=? AND base_revision=?
                          AND committed_revision IS NULL""", (party_id, turn_id, revision))
            return self._window_snapshot(db, party)

    def note(self, owner, party_id, revision, note_id, remove):
        with self._write() as db:
            party = self._party(db, owner, party_id)
            self._check_revision(party, revision)
            if self._pending(db, party):
                raise PartyConflict("Сначала завершите текущий ход.")
            state = json.loads(party["state"])
            notes = state.get("notes") or []
            for i, note in enumerate(notes):
                if isinstance(note, dict) and str(note.get("id")) == note_id:
                    if remove:
                        notes.pop(i)
                    else:
                        note["unread"] = False
                    state["notes"] = notes
                    db.execute("UPDATE party SET state=?,revision=revision+1,updated_at=? WHERE id=?",
                               (_encode(state), time(), party_id))
                    break
            return self._window_snapshot(db, self._party(db, owner, party_id))

    def death_mode(self, owner, party_id, revision, mode):
        """Смена правила нуля хитов. Это настройка, а не событие истории.

        Отдельный путь нужен потому, что режим не должен зависеть от хода:
        игрок меняет его в листе, и ни модель, ни бросок к этому не причастны.
        """
        with self._write() as db:
            party = self._party(db, owner, party_id)
            self._check_revision(party, revision)
            if self._pending(db, party):
                raise PartyConflict("Сначала завершите текущий ход.")
            state = json.loads(party["state"])
            state["death_mode"] = mode
            db.execute("UPDATE party SET state=?,revision=revision+1,updated_at=? WHERE id=?",
                       (_encode(state), time(), party_id))
            return self._window_snapshot(db, self._party(db, owner, party_id))

    def story_mode(self, owner, party_id, revision, mode):
        """Смена режима истории: сколько кубиков в рассказе. Как и правило смерти — настройка листа."""
        with self._write() as db:
            party = self._party(db, owner, party_id)
            self._check_revision(party, revision)
            if self._pending(db, party):
                raise PartyConflict("Сначала завершите текущий ход.")
            state = json.loads(party["state"])
            state["story_mode"] = mode
            if mode == "free":
                # Свободный режим: бросков нет, ожидающая карточка проверки теряет смысл.
                state["pending_check"] = None
            db.execute("UPDATE party SET state=?,revision=revision+1,updated_at=? WHERE id=?",
                       (_encode(state), time(), party_id))
            return self._window_snapshot(db, self._party(db, owner, party_id))

    def content_mode(self, owner, party_id, revision, mode, consent=False):
        """Смена режима содержания: обычный или 18+.

        18+ включается только с согласием в этом же запросе: запись согласия хранит редакцию
        дисклеймера (CONSENT_VERSION), на которую согласился игрок. Выключение согласия не
        требует. Как и режим истории — настройка листа, а не событие истории.
        """
        mode = normalize_content_mode(mode)
        if mode == MATURE and not consent:
            raise ValueError(CONSENT_REQUIRED)
        with self._write() as db:
            party = self._party(db, owner, party_id)
            self._check_revision(party, revision)
            if self._pending(db, party):
                raise PartyConflict("Сначала завершите текущий ход.")
            state = json.loads(party["state"])
            state["content_mode"] = mode
            state["content_consent"] = consent_record() if mode == MATURE else None
            db.execute("UPDATE party SET state=?,revision=revision+1,updated_at=? WHERE id=?",
                       (_encode(state), time(), party_id))
            return self._window_snapshot(db, self._party(db, owner, party_id))

    def death_choice(self, owner, party_id, revision, choice):
        """Проводит выбранный после гибели исход.

        Откат — единственный, кому нужна база: он возвращает состояние и
        ревизию к точке перед смертельным ударом и стирает ходы после неё.
        Остальные просто меняют лист.

        Ходы удаляются именно запросом к party_turn, а не «сдвигом» состояния:
        история партии собирается из этих строк, и оставить их значило бы
        сохранить в переписке смерть, которой больше не было.
        """
        with self._write() as db:
            party = self._party(db, owner, party_id)
            self._check_revision(party, revision)
            if self._pending(db, party):
                raise PartyConflict("Сначала завершите текущий ход.")
            state = json.loads(party["state"])
            if is_finished(state):
                raise PartyConflict("История уже окончена.")
            if not death_choice_pending(state):
                raise PartyConflict("Герой жив — выбирать нечего.")
            if choice == REWIND:
                # Лимит проверяется здесь, а не только в интерфейсе: кнопку
                # можно нажать из старой вкладки, а счётчик — часть правил.
                if rewinds_left(state) <= 0:
                    # Отказ говорит голосом мира, а не счётчиком: игрок должен
                    # понять, что случилось, не сверяясь с числами.
                    raise PartyConflict(f"{REWIND_SILENCE} Мольбы за кампанию "
                                        f"истрачены: {REWIND_LIMIT} из {REWIND_LIMIT}. "
                                        f"Остаются новая жизнь или конец истории.")
                restored = resolve(state, REWIND)
                if not restored:
                    raise PartyConflict("Точки возврата нет: герой погиб до того, "
                                        "как появилась эта возможность.")
                fresh, target = restored
                if target >= party["revision"]:
                    raise PartyConflict("Возвращаться некуда: сцена не менялась.")
                db.execute("DELETE FROM party_turn WHERE party_id=? AND committed_revision>?",
                           (party_id, target))
                db.execute("UPDATE party SET revision=?,state=?,updated_at=? WHERE id=?",
                           (target, _encode(fresh), time(), party_id))
            elif choice in (NEW_LIFE, END):
                fresh = resolve(state, choice)
                db.execute("UPDATE party SET state=?,revision=revision+1,updated_at=? WHERE id=?",
                           (_encode(fresh), time(), party_id))
            else:
                raise ValueError("Неизвестный исход.")
            return self._window_snapshot(db, self._party(db, owner, party_id))

    def summary(self, party_id):
        with closing(self._connect()) as db:
            row = db.execute("SELECT summary,folded FROM party WHERE id=?", (party_id,)).fetchone()
        return {"text": row["summary"], "folded": row["folded"]} if row else {"text": "", "folded": 0}

    def save_summary(self, party_id, text, folded):
        with self._write() as db:
            db.execute("UPDATE party SET summary=?,folded=? WHERE id=? AND folded<?",
                       (text, folded, party_id, folded))
