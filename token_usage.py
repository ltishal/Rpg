"""Server-side records of model usage for each game turn."""

import math
import json
import os
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from flask import Response, current_app, render_template, request


def state_turn_id(header):
    try:
        return UUID(header).hex if header else uuid4().hex
    except ValueError:
        return uuid4().hex


def percentile(values, q):
    """Nearest-rank percentile (q in 0..100). No interpolation: n is small and this is honest."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = math.ceil(q / 100 * len(ordered)) - 1
    return ordered[max(0, min(rank, len(ordered) - 1))]


def _detail(usage, group, key, upper):
    info = getattr(usage, group, None)
    value = info.get(key) if isinstance(info, dict) else getattr(info, key, None)
    return value if type(value) is int and upper is not None and 0 <= value <= upper else None


def estimate(row, rates):
    """Price per million tokens, keyed by exact returned model id. No implicit tariffs."""
    price = rates.get(row["model"]) if isinstance(rates, dict) else None
    if not isinstance(price, list) or len(price) != 3 or row["input_tokens"] is None:
        return None
    if not all(type(v) in (float, int) and 0 <= v < 1e9 for v in price):
        return None
    fresh, hit, output = price
    cached = row["cached_tokens"]
    if cached is None and fresh != hit:
        return None
    cached = cached or 0
    return ((row["input_tokens"]-cached)*fresh + cached*hit + row["output_tokens"]*output)/1e6


# Alpha 7.8.0: имена и типы колонок — только из этого списка. Раньше ALTER TABLE
# собирался f-строкой из внутреннего кортежа; теперь имя сверяется с whitelist-ом,
# а в SQL попадает только кавыченный идентификатор из него же — случайная правка
# списка не превращается в инъекцию.
USAGE_EXTRA_COLUMNS = (
    ("latency_ms", "INTEGER"), ("cached_tokens", "INTEGER"), ("thinking_tokens", "INTEGER"),
    ("scene_type", "TEXT"), ("sheet_diag", "TEXT"),
)
_USAGE_COLUMN_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")
_USAGE_COLUMN_KINDS = frozenset({"INTEGER", "TEXT", "REAL"})


def _add_column_sql(name, kind):
    """ALTER TABLE ADD COLUMN для колонки из whitelist-а USAGE_EXTRA_COLUMNS."""
    if (name, kind) not in USAGE_EXTRA_COLUMNS or not _USAGE_COLUMN_NAME.match(name):
        raise ValueError(f"неизвестная колонка model_usage: {name!r} {kind!r}")
    if kind not in _USAGE_COLUMN_KINDS:
        raise ValueError(f"неизвестный тип колонки model_usage: {kind!r}")
    return f'ALTER TABLE model_usage ADD COLUMN "{name}" {kind}'


class TokenUsage:
    def __init__(self, path):
        self.path = path

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            db.execute("""
                CREATE TABLE IF NOT EXISTS model_usage (
                    id INTEGER PRIMARY KEY, turn_id TEXT NOT NULL,
                    recorded_at TEXT NOT NULL, stage TEXT NOT NULL,
                    model TEXT NOT NULL, input_tokens INTEGER,
                    output_tokens INTEGER, total_tokens INTEGER, latency_ms INTEGER
                )
            """)
            # Existing databases predate latency tracking; add it in place.
            columns = {row[1] for row in db.execute("PRAGMA table_info(model_usage)")}
            for name, kind in USAGE_EXTRA_COLUMNS:
                if name not in columns:
                    try:
                        db.execute(_add_column_sql(name, kind))
                    except sqlite3.OperationalError:
                        if name not in {r[1] for r in db.execute("PRAGMA table_info(model_usage)")}:
                            raise
            db.execute("CREATE INDEX IF NOT EXISTS usage_turn_idx ON model_usage (turn_id)")
            db.execute("CREATE INDEX IF NOT EXISTS usage_time_idx ON model_usage (recorded_at)")
        except sqlite3.Error:
            db.close()
            raise
        return db

    def record(self, turn_id, stage, model, usage, latency_ms=None, *, scene_type=None, sheet_diag=None):
        counts = tuple(getattr(usage, field, None) for field in
                       ("prompt_tokens", "completion_tokens", "total_tokens"))
        if not all(isinstance(value, int) and value >= 0 for value in counts):
            counts = (None, None, None)
        try:
            with closing(self._connect()) as db, db:
                db.execute("""
                    INSERT INTO model_usage
                      (turn_id, recorded_at, stage, model, input_tokens, output_tokens,
                       total_tokens, latency_ms, cached_tokens, thinking_tokens, scene_type, sheet_diag)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (turn_id, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                      stage, model, *counts, latency_ms,
                      _detail(usage, "prompt_tokens_details", "cached_tokens", counts[0]),
                      _detail(usage, "completion_tokens_details", "reasoning_tokens", counts[1]), scene_type,
                      sheet_diag))
        except sqlite3.Error:
            current_app.logger.exception("Не удалось записать расход токенов")

    def latency_summary(self, days=7, limit=20_000):
        """p50/p95 per stage. The average hides the tail, and the tail is what players feel."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        try:
            with closing(self._connect()) as db:
                rows = db.execute("""
                    SELECT stage, latency_ms FROM model_usage
                    WHERE latency_ms IS NOT NULL AND recorded_at >= ?
                    ORDER BY id DESC LIMIT ?
                """, (cutoff, limit)).fetchall()
        except sqlite3.Error:
            current_app.logger.exception("Не удалось прочитать задержки")
            return []
        buckets = {}
        for row in rows:
            buckets.setdefault(row["stage"], []).append(row["latency_ms"])
        return [{"stage": stage, "calls": len(values),
                 "p50": percentile(values, 50), "p95": percentile(values, 95),
                 "max": max(values)}
                for stage, values in sorted(buckets.items())]

    def recent_turns(self, page):
        with closing(self._connect()) as db:
            rows = db.execute("""
                WITH recent_turns AS (
                    SELECT turn_id, MIN(id) AS first_id
                    FROM model_usage GROUP BY turn_id
                    ORDER BY first_id DESC LIMIT 51 OFFSET ?
                )
                SELECT model_usage.* FROM recent_turns
                JOIN model_usage USING (turn_id)
                ORDER BY recent_turns.first_id DESC, model_usage.id
            """, ((page - 1) * 50,)).fetchall()
        turns = {}
        for row in rows:
            turn = turns.setdefault(row["turn_id"], {
                "date": row["recorded_at"], "total": 0, "input": 0, "output": 0,
                "missing": 0, "calls": [],
            })
            turn["calls"].append(row)
            if row["total_tokens"] is None:
                turn["missing"] += 1
            else:
                turn["total"] += row["total_tokens"]
                turn["input"] += row["input_tokens"]
                turn["output"] += row["output_tokens"]
        return list(turns.values())[:50], len(turns) > 50

    def dashboard(self):
        password = os.environ.get("TOKEN_ADMIN_PASSWORD", "")
        auth = request.authorization
        headers = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex",
                   "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"}
        if not password:
            return Response("Not found", 404, headers)
        if (not auth or auth.type != "basic" or auth.username != "admin"
                or not secrets.compare_digest((auth.password or "").encode(), password.encode())):
            headers["WWW-Authenticate"] = 'Basic realm="Token usage", charset="UTF-8"'
            return Response("Authentication required", 401, headers)
        page = max(1, min(request.args.get("page", 1, type=int), 1_000_000))
        try:
            turns, more = self.recent_turns(page)
        except sqlite3.Error:
            current_app.logger.exception("Не удалось прочитать расход токенов")
            return Response("Token usage temporarily unavailable", 503, headers)
        try:
            rates = json.loads(os.getenv("RPG_RATES_USD", "{}"))
        except (ValueError, RecursionError):
            rates = {}
        groups = {}
        for turn in turns:
            for row in turn["calls"]:
                key = (row["model"], row["scene_type"] or row["stage"])
                group = groups.setdefault(key, dict(calls=0, measured=0, input=0, output=0))
                group["calls"] += 1
                if row["total_tokens"] is not None:
                    group["measured"] += 1
                    group["input"] += row["input_tokens"]
                    group["output"] += row["output_tokens"]
            prices = [estimate(row, rates) for row in turn["calls"]]
            turn["cost"] = sum(prices) if None not in prices else None
        return Response(render_template("token_usage.html", turns=turns, page=page, more=more,
                                        latency=self.latency_summary(), groups=groups),
                        headers=headers)
