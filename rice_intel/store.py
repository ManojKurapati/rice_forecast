"""Local SQLite cache. One tidy table: one row per source/flow/code/partner/month."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

import pandas as pd

from .config import DATA_DIR, DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS trade (
    source     TEXT NOT NULL,   -- tradestat | comtrade | comtrade_mirror | manual
    exporter   TEXT NOT NULL,   -- INDIA | VIETNAM | WORLD ...
    importer   TEXT NOT NULL,   -- destination country name (upper case) or WORLD
    reporter   TEXT NOT NULL,   -- who reported the figure
    hs_code    TEXT NOT NULL,
    variety    TEXT NOT NULL,
    period     TEXT NOT NULL,   -- YYYY-MM, or YYYY-13 for annual-only data
    qty_t      REAL,            -- tonnes
    value_usd  REAL,            -- US$ (FOB for exporter reports, usually CIF for importer reports)
    status     TEXT,            -- provisional / revised flags as published
    fetched_at TEXT,
    PRIMARY KEY (source, exporter, importer, reporter, hs_code, period)
);
CREATE TABLE IF NOT EXISTS fetch_log (
    key TEXT PRIMARY KEY, fetched_at TEXT, rows INTEGER
);
CREATE TABLE IF NOT EXISTS prices (
    series TEXT, period TEXT, usd_t REAL, PRIMARY KEY (series, period)
);
"""


@contextmanager
def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=60)
    con.executescript(SCHEMA)
    try:
        yield con
        con.commit()
    finally:
        con.close()


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


COLS = ["source", "exporter", "importer", "reporter", "hs_code", "variety", "period",
        "qty_t", "value_usd", "status"]


def upsert_trade(rows: list[dict]):
    """Insert or update rows. A None qty/value never overwrites an existing number."""
    if not rows:
        return 0
    ts = now()
    with connect() as con:
        con.executemany(
            f"""INSERT INTO trade ({",".join(COLS)}, fetched_at)
                VALUES ({",".join("?" * len(COLS))}, ?)
                ON CONFLICT(source, exporter, importer, reporter, hs_code, period) DO UPDATE SET
                  qty_t = COALESCE(excluded.qty_t, trade.qty_t),
                  value_usd = COALESCE(excluded.value_usd, trade.value_usd),
                  status = COALESCE(excluded.status, trade.status),
                  variety = excluded.variety,
                  fetched_at = excluded.fetched_at""",
            [tuple(r.get(c) for c in COLS) + (ts,) for r in rows],
        )
    return len(rows)


def log_fetch(key: str, rows: int):
    with connect() as con:
        con.execute("INSERT OR REPLACE INTO fetch_log VALUES (?,?,?)", (key, now(), rows))


def fetched_keys() -> set[str]:
    with connect() as con:
        return {r[0] for r in con.execute("SELECT key FROM fetch_log")}


def forget_fetches(prefix: str):
    with connect() as con:
        con.execute("DELETE FROM fetch_log WHERE key LIKE ?", (prefix + "%",))


def upsert_prices(df: pd.DataFrame):
    with connect() as con:
        con.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?)",
                        df[["series", "period", "usd_t"]].itertuples(index=False))


def load_trade(**where) -> pd.DataFrame:
    sql, args = "SELECT * FROM trade", []
    if where:
        clauses = []
        for k, v in where.items():
            if isinstance(v, (list, tuple, set)):
                clauses.append(f"{k} IN ({','.join('?' * len(v))})")
                args += list(v)
            else:
                clauses.append(f"{k} = ?")
                args.append(v)
        sql += " WHERE " + " AND ".join(clauses)
    with connect() as con:
        return pd.read_sql_query(sql, con, params=args)


def load_prices() -> pd.DataFrame:
    with connect() as con:
        return pd.read_sql_query("SELECT * FROM prices", con)


def freshness() -> pd.DataFrame:
    with connect() as con:
        return pd.read_sql_query(
            """SELECT source, exporter, MIN(period) first_month, MAX(period) last_month,
                      COUNT(*) rows, MAX(fetched_at) last_download
               FROM trade WHERE period NOT LIKE '%-13' GROUP BY source, exporter""", con)
