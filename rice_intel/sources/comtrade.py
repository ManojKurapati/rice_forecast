"""UN Comtrade (official customs data that governments report to the UN).

Used for:
  * Vietnam's exports. Vietnam stopped reporting to Comtrade after 2023, so we use
    "mirror" data: what importing countries declare they bought from Vietnam (monthly).
  * Vietnam's own annual reports (up to 2023) for cross-checking.
  * Benin's own annual import records by supplier country.
Only HS 6-digit detail exists here (milled / broken / brown / paddy).
"""
import time
import unicodedata
from datetime import date

import requests

from .. import store
from ..config import CA_BUNDLE, COMTRADE_API_KEY, HTTP_TIMEOUT, START_YEAR
from ..varieties import HS6, variety_of

PREVIEW = "https://comtradeapi.un.org/public/v1/preview/C"
FULL = "https://comtradeapi.un.org/data/v1/get/C"
REF = "https://comtradeapi.un.org/files/v1/app/reference/partnerAreas.json"
CODES = {"INDIA": 699, "VIETNAM": 704, "BENIN": 204, "WORLD": 0}
CMD = ",".join(HS6)

# Comtrade names -> TradeStat-style names, so countries line up across sources.
NAME_FIXES = {"COTE D'IVOIRE": "COTE D' IVOIRE", "VIET NAM": "VIETNAM",
              "UNITED STATES OF AMERICA": "USA", "UNITED REP. OF TANZANIA": "TANZANIA",
              "DEM. REP. OF THE CONGO": "CONGO D. REP.", "CHINA, HONG KONG SAR": "HONG KONG",
              "REP. OF KOREA": "KOREA RP", "UNITED ARAB EMIRATES": "UNITED ARAB EMIRATES",
              "RUSSIAN FEDERATION": "RUSSIA", "TURKIYE": "TURKEY"}

class QuotaExceeded(RuntimeError):
    pass


QUOTA_MSG = ("UN Comtrade's free daily quota is used up. What was downloaded is saved; run the update "
             "again tomorrow and it continues where it stopped. A free COMTRADE_API_KEY raises the limit.")

_session = requests.Session()
_session.verify = CA_BUNDLE
_names: dict[int, str] = {}


def norm(name: str) -> str:
    n = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().upper().strip()
    return NAME_FIXES.get(n, n)


def country_names():
    if not _names:
        r = _session.get(REF, timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        for c in r.json()["results"]:
            _names[int(c["PartnerCode"])] = norm(c["PartnerDesc"])
        _names[0] = "WORLD"
    return _names


def get(freq: str, **params):
    base = FULL if COMTRADE_API_KEY else PREVIEW
    headers = {"Ocp-Apim-Subscription-Key": COMTRADE_API_KEY} if COMTRADE_API_KEY else {}
    for attempt in range(6):
        try:
            r = _session.get(f"{base}/{freq}/HS", params=params, headers=headers,
                             timeout=HTTP_TIMEOUT)
            if r.status_code == 403 and "quota" in r.text.lower():
                raise QuotaExceeded(QUOTA_MSG)
            if r.status_code == 429:
                raise requests.HTTPError("rate limited")
            r.raise_for_status()
            js = r.json()
            if js.get("error"):
                raise RuntimeError(js["error"])
            time.sleep(0.4 if COMTRADE_API_KEY else 1.2)
            return js.get("data") or []
        except (requests.RequestException, ValueError) as e:
            if attempt == 5:
                raise RuntimeError(f"Comtrade request failed: {params}: {e}") from e
            time.sleep(5 * (attempt + 1))


def _rows(data, source, exporter_fn, importer_fn, period_fn):
    names = country_names()
    out = []
    for d in data:
        if d.get("customsCode") not in (None, "C00") or d.get("motCode") not in (None, 0):
            continue
        if d.get("partner2Code") not in (None, 0):
            continue
        kg = d.get("netWgt") or (d.get("qty") if d.get("qtyUnitCode") == 8 else None)
        out.append(dict(
            source=source, exporter=exporter_fn(d, names), importer=importer_fn(d, names),
            reporter=names.get(d["reporterCode"], str(d["reporterCode"])),
            hs_code=d["cmdCode"], variety=variety_of(d["cmdCode"]), period=period_fn(d),
            qty_t=kg / 1000 if kg else None, value_usd=d.get("primaryValue"),
            status="estimated" if d.get("isQtyEstimated") else "reported"))
    return out


def _months(start_year):
    t = date.today()
    y, m = start_year, 1
    while (y, m) <= (t.year, t.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def update_vietnam_mirror(start_year=START_YEAR, refresh_months=18, progress=print):
    """Monthly imports FROM Vietnam as declared by every reporting importer."""
    done = store.fetched_keys()
    t = date.today()
    cutoff = t.year * 12 + t.month - refresh_months
    todo = [(y, m) for y, m in _months(start_year)
            if f"mirror:VN:{y}{m:02d}" not in done or y * 12 + m > cutoff]
    progress(f"Comtrade (Vietnam mirror): {len(todo)} months to download")
    total = 0
    for i, (y, m) in enumerate(todo, 1):
        try:
            data = get("M", period=f"{y}{m:02d}", cmdCode=CMD, flowCode="M",
                       partnerCode=CODES["VIETNAM"])
        except QuotaExceeded:
            progress("  " + QUOTA_MSG)
            break
        rows = _rows(data, "comtrade_mirror", lambda d, n: "VIETNAM",
                     lambda d, n: n.get(d["reporterCode"], str(d["reporterCode"])),
                     lambda d: f"{y}-{m:02d}")
        store.upsert_trade(rows)
        store.log_fetch(f"mirror:VN:{y}{m:02d}", len(rows))
        total += len(rows)
        if i % 12 == 0 or i == len(todo):
            progress(f"  mirror {i}/{len(todo)} months, {total} rows")
    return total


def update_annual(start_year=START_YEAR, progress=print):
    """Vietnam's own annual exports by destination, and Benin's annual imports by origin.
    Annual data arrives a year or more late, so only completed years are requested, and
    the last two are re-checked each time."""
    done = store.fetched_keys()
    last = date.today().year - 1
    total = 0
    try:
        for y in range(start_year, last + 1):
            key = f"annual:{y}"
            if key in done and y < last - 1:
                continue
            n = 0
            for code in HS6:
                data = get("A", period=str(y), reporterCode=CODES["VIETNAM"], cmdCode=code,
                           flowCode="X")
                n += store.upsert_trade(_rows(data, "comtrade", lambda d, nm: "VIETNAM",
                                              lambda d, nm: nm.get(d["partnerCode"], str(d["partnerCode"])),
                                              lambda d: f"{y}-13"))
            data = get("A", period=str(y), reporterCode=CODES["BENIN"], cmdCode=CMD, flowCode="M")
            n += store.upsert_trade(_rows(data, "comtrade",
                                          lambda d, nm: nm.get(d["partnerCode"], str(d["partnerCode"])),
                                          lambda d, nm: "BENIN", lambda d: f"{y}-13"))
            store.log_fetch(key, n)
            total += n
    except QuotaExceeded:
        progress("  " + QUOTA_MSG)
    progress(f"Comtrade annual (Vietnam exports, Benin imports): {total} rows")
    return total
