"""Data helpers behind the interactive dashboard: grouping by period, drill-downs,
FOB ranges and the landed-cost calculator. Pure pandas, so they're easy to test."""
from dataclasses import dataclass

import pandas as pd

from . import series, store
from .varieties import INDIA_CODES

FREQS = {"Month": "M", "Quarter": "Q", "Year": "Y"}


def bucket(period: pd.Series, freq: str) -> pd.Series:
    """'2026-09' -> '2026-09' (M), '2026-Q3' (Q) or '2026' (Y)."""
    if freq == "M":
        return period
    y = period.str[:4]
    if freq == "Y":
        return y
    q = ((period.str[5:7].astype(int) - 1) // 3 + 1).astype(str)
    return y + "-Q" + q


def india_trade() -> pd.DataFrame:
    """All India rows (destinations and WORLD totals), monthly only."""
    df = store.load_trade(source="tradestat")
    return df[~df["period"].str.endswith("-13")].copy()


def volumes(df: pd.DataFrame, freq: str, importer: str = "WORLD", varieties=None,
            start: str | None = None, end: str | None = None) -> pd.DataFrame:
    d = df[df["importer"] == importer]
    if varieties:
        d = d[d["variety"].isin(varieties)]
    if start:
        d = d[d["period"] >= start]
    if end:
        d = d[d["period"] <= end]
    d = d.assign(bucket=bucket(d["period"], freq))
    g = d.groupby(["bucket", "variety"], as_index=False)[["qty_t", "value_usd"]].sum(min_count=1)
    g["fob_avg"] = g["value_usd"] / g["qty_t"]
    return g.sort_values("bucket")


def in_bucket(periods: pd.Series, b: str, freq: str) -> pd.Series:
    return bucket(periods, freq) == b


def destinations(df: pd.DataFrame, varieties=None, start=None, end=None, freq="M", b=None,
                 min_lot_t=series.DEFAULT_MIN_LOT_T) -> pd.DataFrame:
    """Destination ranking with volume, value and FOB avg/min/max over the window."""
    d = df[df["importer"] != "WORLD"]
    if varieties:
        d = d[d["variety"].isin(varieties)]
    if start:
        d = d[d["period"] >= start]
    if end:
        d = d[d["period"] <= end]
    if b is not None:
        d = d[in_bucket(d["period"], b, freq)]
    g = d.groupby("importer", as_index=False)[["qty_t", "value_usd"]].sum(min_count=1)
    g = g[g["qty_t"] > 0]
    g["share"] = g["qty_t"] / g["qty_t"].sum()
    g["fob_avg"] = g["value_usd"] / g["qty_t"]
    # monthly prices per market (big-enough lots only) -> min / max over the window
    m = d.groupby(["importer", "period"], as_index=False)[["qty_t", "value_usd"]].sum(min_count=1)
    m = m[(m["qty_t"] >= min_lot_t) & (m["value_usd"] > 0)]
    m["p"] = m["value_usd"] / m["qty_t"]
    mm = m.groupby("importer")["p"].agg(fob_min="min", fob_max="max").reset_index()
    g = g.merge(mm, on="importer", how="left")
    g["importer"] = g["importer"].str.title()
    g[["qty_t", "value_usd"]] = g[["qty_t", "value_usd"]].round(0)
    return g.sort_values("qty_t", ascending=False).reset_index(drop=True)


def codes_split(df: pd.DataFrame, variety: str, importer: str, b: str, freq: str) -> pd.DataFrame:
    """8-digit customs codes behind one variety, market and period."""
    d = df[(df["variety"] == variety) & (df["importer"] == importer) & in_bucket(df["period"], b, freq)]
    g = d.groupby("hs_code", as_index=False)[["qty_t", "value_usd"]].sum(min_count=1)
    g["description"] = g["hs_code"].map(lambda c: INDIA_CODES.get(c, ("", "?"))[1])
    g["fob_avg"] = g["value_usd"] / g["qty_t"]
    g[["qty_t", "value_usd"]] = g[["qty_t", "value_usd"]].round(0)
    return g[g["qty_t"] > 0].sort_values("qty_t", ascending=False)


def fob_by_bucket(uv: pd.DataFrame, freq: str, trim=0.0, start=None, end=None) -> pd.DataFrame:
    """Avg / min / max FOB per period bucket and variety, across every market-month price
    in the bucket. min_at / max_at say which market (and month) set the extreme."""
    u = uv
    if start:
        u = u[u["period"] >= start]
    if end:
        u = u[u["period"] <= end]
    u = u.assign(bucket=bucket(u["period"], freq),
                 where=u["importer"].str.title() + (" " + u["period"] if freq != "M" else ""))
    r = series.fob_range(u, ["bucket", "variety"], over="where", trim=trim).sort_values("bucket")
    if not r.empty:
        r[["qty_t", "value_usd"]] = r[["qty_t", "value_usd"]].round(0)
    return r


@dataclass
class CostInputs:
    freight_usd_t: float = 45.0        # ocean freight to Cotonou
    insurance_pct: float = 0.3         # of CIF value
    port_usd_t: float = 25.0           # port, handling, clearing
    duties_pct: float = 0.0            # import duties & taxes on CIF
    inland_usd_t: float = 0.0          # trucking to the mill / warehouse
    usd_xof: float = 600.0             # 1 US$ in CFA francs


def landed_cost(fob_usd_t: float, c: CostInputs) -> dict:
    """Landed cost per tonne from a FOB price and the user's cost assumptions."""
    cfr = fob_usd_t + c.freight_usd_t
    insurance = cfr * c.insurance_pct / 100
    cif = cfr + insurance
    duties = cif * c.duties_pct / 100
    landed = cif + duties + c.port_usd_t + c.inland_usd_t
    return {"FOB": fob_usd_t, "Freight": c.freight_usd_t, "Insurance": insurance, "CIF": cif,
            "Duties & taxes": duties, "Port & handling": c.port_usd_t, "Inland transport": c.inland_usd_t,
            "Landed (US$/t)": landed, "Landed (XOF/kg)": landed * c.usd_xof / 1000}
