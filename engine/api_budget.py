"""Persistent daily guard for outbound model attempts (UTC).

Alpha 7.6.6: предел — по желанию. Предел None, 0, отрицательное число, а также
переменная окружения со значением 0 / off / none / нет / unlimited / пусто значат
«без предела» для этого счётчика. Счётчики calls/units всё равно пишутся в
api_budget — по ним видно, сколько за день израсходовано.

Пределы читаются из окружения при старте (app.py): API_DAILY_CALLS,
API_OWNER_DAILY_CALLS, API_DAILY_UNITS. Не заданы — без предела; целое > 0 — предел;
не число — значение по умолчанию (у app.py это «без предела»).
"""
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

# Что в переменной окружения значит «лимита нет».
UNLIMITED_VALUES = ("", "0", "off", "none", "нет", "unlimited", "без лимита")


class BudgetExceeded(RuntimeError):
    pass


def limit_from_env(name, default=None):
    """Предел из окружения: не задана — default; 0/off/none/пусто — None (без предела);
    не число — default; отрицательное — None."""
    raw = os.getenv(name)
    if raw is None:
        return default
    text = raw.strip().lower()
    if text in UNLIMITED_VALUES:
        return None
    try:
        value = int(text)
    except ValueError:
        return default
    return value if value > 0 else None


def _capped(limit):
    """True, если предел задан числом > 0; None/0/отрицательное — без предела."""
    return limit is not None and int(limit) > 0


class ApiBudget:
    def __init__(self,path,global_calls=None,owner_calls=None,global_units=None):
        self.path=path
        self.global_calls=global_calls
        self.owner_calls=owner_calls
        self.global_units=global_units
        with closing(sqlite3.connect(path,timeout=10)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS api_budget(day TEXT, scope TEXT, calls INTEGER NOT NULL, units INTEGER NOT NULL, PRIMARY KEY(day,scope))')

    def reserve(self,owner,units,day=None):
        day=day or datetime.now(timezone.utc).date().isoformat()
        units=max(1,int(units))
        scopes=[('global',self.global_calls,self.global_units)]
        if owner: scopes.append(('owner:'+owner,self.owner_calls,None))
        with closing(sqlite3.connect(self.path,timeout=10)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            for scope,limit,unit_limit in scopes:
                row=db.execute('SELECT calls,units FROM api_budget WHERE day=? AND scope=?',(day,scope)).fetchone() or (0,0)
                if (_capped(limit) and row[0]>=limit) or (_capped(unit_limit) and row[1]+units>unit_limit):
                    raise BudgetExceeded('Дневной лимит обращений к ИИ исчерпан. Попробуйте позже.')
                db.execute('INSERT INTO api_budget VALUES (?,?,1,?) ON CONFLICT(day,scope) DO UPDATE SET calls=calls+1, units=units+excluded.units',(day,scope,units))


def estimated_units(options):
    # Conservative character-based proxy, NOT tokenizer/billing exact.
    extra=options.get('extra_body') or {}
    limit=extra.get('max_completion_tokens') or options.get('max_completion_tokens') or options.get('max_tokens') or 4096
    return sum(len(str(m.get('content','')).encode('utf-8')) for m in options.get('messages',[]) if isinstance(m,dict))+int(limit)
