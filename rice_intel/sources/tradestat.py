"""India: Ministry of Commerce, Export Import Data Bank (monthly), tradestat.commerce.gov.in.

Page used: MEIDB > Commodity-wise all countries (export). One request returns, for one
8-digit code and one month, every destination country for that month AND the same month a
year earlier. We query every second year, so each request fills two months of history.
"""
import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date

import requests

from .. import store
from ..config import CA_BUNDLE, HTTP_TIMEOUT, START_YEAR, TRADESTAT_WORKERS
from ..varieties import INDIA_CODES

URL = "https://tradestat.commerce.gov.in/meidb/commodity_wise_all_countries_export"
MEASURES = {"qty": "2", "value": "1"}  # 2 = quantity (kg), 1 = US$ million
MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}

# TradeStat spellings -> names used everywhere else in the tool.
NAME_FIXES = {"COTE D' IVOIRE": "COTE D' IVOIRE", "BANGLADESH PR": "BANGLADESH",
              "U ARAB EMTS": "UNITED ARAB EMIRATES", "U S A": "USA", "U K": "UNITED KINGDOM",
              "SAUDI ARAB": "SAUDI ARABIA", "VIETNAM SOC REP": "VIETNAM", "GUINEA BISSAU": "GUINEA-BISSAU"}

_local = threading.local()


class TradeStatError(RuntimeError):
    pass


def _session():
    if getattr(_local, "s", None) is None:
        s = requests.Session()
        s.verify = CA_BUNDLE
        s.headers["User-Agent"] = "Mozilla/5.0 (rice-intel research tool)"
        _local.s, _local.token = s, None
    return _local.s


def _token(refresh=False):
    s = _session()
    if refresh or not _local.token:
        page = s.get(URL, timeout=HTTP_TIMEOUT).text
        m = re.search(r'name="_token" value="([^"]+)"', page)
        if not m:
            raise TradeStatError("TradeStat form not found - the site layout may have changed")
        _local.token = m.group(1)
    return _local.token


def _clean(cell: str) -> str:
    txt = html.unescape(re.sub(r"<[^>]+>", "", cell)).replace("\xa0", " ")
    return re.sub(r"\s+", " ", txt).strip()


def _num(txt: str):
    txt = txt.replace(",", "").strip()
    try:
        return float(txt)
    except ValueError:
        return None


def parse(page: str):
    """Return [(period, status)] for the 2 month columns and {country: (prev, cur)}."""
    tables = re.findall(r"<table.*?</table>", page, re.S)
    if not tables:
        return None, {}
    rows = [[_clean(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
            for tr in re.findall(r"<tr.*?</tr>", tables[0], re.S)]
    header = next((r for r in rows if len(r) > 3 and r[1].lower() == "country"), None)
    if not header:
        return None, {}
    cols = []
    for h in header[2:4]:  # e.g. 'Sep-2025 (R)', 'Sep-2026 (F)'
        m = re.match(r"([A-Za-z]{3})-(\d{4})\s*\((\w)\)", h)
        if not m:
            raise TradeStatError(f"Unexpected column header {h!r}")
        cols.append((f"{m.group(2)}-{MONTHS[m.group(1).title()]:02d}", m.group(3)))
    data = {}
    for r in rows:
        if len(r) >= 4 and r[0].isdigit():
            name = NAME_FIXES.get(r[1].upper(), r[1].upper())
            data[name] = (_num(r[2]), _num(r[3]))
    return cols, data


def fetch_one(code: str, year: int, month: int, measure: str):
    form = {"_token": _token(), "cwacexMonth": str(month), "cwacexYear": str(year),
            "cwacexReportVal": MEASURES[measure], "cwacexReportYear": "2", "cwacexHSCODE": code}
    for attempt in range(4):
        try:
            r = _session().post(URL, data=form, timeout=HTTP_TIMEOUT)
            if r.status_code in (404, 419):  # expired session / token
                _local.token = None
                form["_token"] = _token(refresh=True)
                if attempt < 3:
                    continue
                raise TradeStatError(f"HTTP {r.status_code}")
            r.raise_for_status()
            # The site issues a fresh one-time token with every page; reuse it.
            m = re.search(r'name="_token" value="([^"]+)"', r.text)
            _local.token = m.group(1) if m else None
            return parse(r.text)
        except (requests.RequestException, TradeStatError):
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))


def to_rows(code, measure, cols, data):
    from ..varieties import variety_of
    rows = []
    for i, (period, status) in enumerate(cols):
        if status not in ("F", "R"):   # 'A' = month not published yet (all zeros)
            continue
        world = 0.0
        for country, vals in data.items():
            v = vals[i]
            if v is None:
                continue
            world += v
            if v == 0:
                continue
            rows.append(_row(code, country, period, status, measure, v, variety_of))
        rows.append(_row(code, "WORLD", period, status, measure, world, variety_of))
    return rows


def _row(code, importer, period, status, measure, v, variety_of):
    qty = v / 1000.0 if measure == "qty" else None          # kg -> t
    val = v * 1e6 if measure == "value" else None           # US$ million -> US$
    return dict(source="tradestat", exporter="INDIA", importer=importer, reporter="INDIA",
                hs_code=code, variety=variety_of(code), period=period, qty_t=qty,
                value_usd=val, status={"F": "provisional", "R": "revised"}.get(status, status))


def jobs(start_year=START_YEAR, refresh_recent_months=4):
    """(code, year, month, measure) requests still needed. Recent months are always
    re-downloaded because India revises provisional figures."""
    today = date.today()
    done = store.fetched_keys()
    # Each request also returns year-1, so query every second year (fixed parity so the
    # schedule doesn't shift when the calendar year changes) plus the current year.
    years = sorted({y for y in range(start_year + 1, today.year + 1) if (y - start_year) % 2 == 1}
                   | {today.year}, reverse=True)
    recent = {(today.year * 12 + today.month - 1 - k) for k in range(refresh_recent_months + 1)}
    out = []
    for code in INDIA_CODES:
        for y0 in years:
            for m in range(1, 13):
                y = y0
                if (y, m) > (today.year, today.month):
                    # month not reached yet this year: last year's figure comes from
                    # querying last year instead
                    y = y0 - 1
                    if y in years:
                        continue
                for meas in MEASURES:
                    key = f"tradestat:{code}:{y}-{m:02d}:{meas}"
                    if key in done and (y * 12 + m - 1) not in recent:
                        continue
                    out.append((code, y, m, meas, key))
    return out


def update(start_year=START_YEAR, progress=print):
    todo = jobs(start_year)
    progress(f"TradeStat (India): {len(todo)} requests to make")
    n_rows, errors = 0, []

    def work(job):
        code, y, m, meas, key = job
        cols, data = fetch_one(code, y, m, meas)
        if not cols:   # code didn't exist yet / nothing published: remember, don't retry
            return key, 0, True
        rows = to_rows(code, meas, cols, data)
        store.upsert_trade(rows)
        return key, len(rows), True

    with ThreadPoolExecutor(TRADESTAT_WORKERS) as pool:
        futs = {pool.submit(work, j): j for j in todo}
        for i, f in enumerate(as_completed(futs), 1):
            try:
                key, n, ok = f.result()
                if ok:
                    store.log_fetch(key, n)
                    n_rows += n
            except Exception as e:  # keep going; report at the end
                errors.append(f"{futs[f][4]}: {e}")
            if i % 50 == 0 or i == len(todo):
                progress(f"  TradeStat {i}/{len(todo)} requests, {n_rows} rows, {len(errors)} errors")
    return n_rows, errors
