"""Turn the raw trade table into clean monthly series for charts and models."""
import pandas as pd

from . import store
from .varieties import INDIA_RESTRICTIONS, INDIA_VARIETIES


def _monthly(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    df = df[~df["period"].str.endswith("-13")]
    g = df.groupby(by + ["period"], as_index=False)[["qty_t", "value_usd"]].sum(min_count=1)
    g["usd_per_t"] = g["value_usd"] / g["qty_t"]
    g.loc[g["qty_t"] < 50, "usd_per_t"] = None  # tiny shipments give noisy unit values
    g["date"] = pd.to_datetime(g["period"] + "-01")
    return g.sort_values("date")


def india(importer: str = "WORLD") -> pd.DataFrame:
    """India monthly exports by variety group to one destination (or WORLD)."""
    df = store.load_trade(source="tradestat", importer=importer)
    if df.empty:
        return df
    return _monthly(df, ["variety"])


def india_destinations(variety: str | None = None, months: int = 12) -> pd.DataFrame:
    """Top destinations over the latest `months` published months."""
    df = store.load_trade(source="tradestat")
    df = df[df["importer"] != "WORLD"]
    if variety:
        df = df[df["variety"] == variety]
    last = sorted(df["period"].unique())[-months:]
    df = df[df["period"].isin(last)]
    g = df.groupby("importer", as_index=False)[["qty_t", "value_usd"]].sum()
    g["share"] = g["qty_t"] / g["qty_t"].sum()
    return g.sort_values("qty_t", ascending=False), (last[0], last[-1]) if last else (None, None)


def vietnam_mirror(importer: str | None = None, min_coverage: float = 0.9):
    """Vietnam monthly exports reconstructed from importer declarations.

    Different countries report with different delays, so the latest months look
    artificially low. We keep a fixed 'panel' of importers that reported in at least
    `min_coverage` of the last 36 months and stop the series at the last month in
    which the whole panel has reported. Returns (series, panel, coverage_note).
    """
    df = store.load_trade(source="comtrade_mirror", exporter="VIETNAM")
    if df.empty:
        return df, [], ""
    df = df[~df["period"].str.endswith("-13")]
    months = sorted(df["period"].unique())
    recent = months[-36:]
    rep = df[df["period"].isin(recent)].groupby("reporter")["period"].nunique()
    panel = sorted(rep[rep >= min_coverage * len(recent)].index)
    reported = df[df["reporter"].isin(panel)].groupby("period")["reporter"].nunique()
    complete = reported[reported >= len(panel)].index
    last_full = max(complete) if len(complete) else months[-1]
    sub = df[df["reporter"].isin(panel) & (df["period"] <= last_full)]
    if importer:
        sub = sub[sub["importer"] == importer]
    s = _monthly(sub, ["variety"])
    share_note = ""
    yr = df[df["period"].str[:4] == str(int(last_full[:4]) - 1)]
    if not yr.empty:
        cov = yr[yr["reporter"].isin(panel)]["qty_t"].sum() / yr["qty_t"].sum()
        share_note = (f"{len(panel)} importing countries that report every month; they bought "
                      f"{cov:.0%} of all recorded Vietnamese rice in {int(last_full[:4]) - 1}. "
                      f"Series ends {last_full} (later months still incomplete).")
    return s, panel, share_note


def vietnam_destinations(year: int | None = None) -> pd.DataFrame:
    df = store.load_trade(source="comtrade_mirror", exporter="VIETNAM")
    if df.empty:
        return df
    if year is None:
        counts = df.groupby(df["period"].str[:4])["reporter"].nunique()
        year = int(counts[counts >= counts.max() * 0.8].index.max())
    df = df[df["period"].str[:4] == str(year)]
    g = df.groupby(["importer", "variety"], as_index=False)[["qty_t", "value_usd"]].sum()
    g["year"] = year
    return g.sort_values("qty_t", ascending=False)


def benin_imports_annual() -> pd.DataFrame:
    df = store.load_trade(source="comtrade", importer="BENIN")
    if df.empty:
        return df
    df["year"] = df["period"].str[:4].astype(int)
    df = df[df["exporter"] != "WORLD"]
    return df.groupby(["year", "exporter", "variety"], as_index=False)[["qty_t", "value_usd"]].sum()


def restriction_flag(variety: str, dates: pd.DatetimeIndex) -> pd.Series:
    flag = pd.Series(0.0, index=dates)
    for start, end, _ in INDIA_RESTRICTIONS.get(variety, []):
        flag[(dates >= pd.Timestamp(start + "-01")) & (dates <= pd.Timestamp(end + "-01"))] = 1.0
    return flag


def published_months(source="tradestat") -> pd.DatetimeIndex:
    """Months for which the source has published figures at all (WORLD row exists)."""
    df = store.load_trade(source=source, importer="WORLD")
    return pd.DatetimeIndex(sorted(pd.to_datetime(df["period"].unique() + "-01")))


def to_ts(df: pd.DataFrame, variety: str, col: str = "qty_t",
          published: pd.DatetimeIndex | None = None) -> pd.Series:
    """Continuous monthly series.

    A month with no row for this destination is a real zero only if the source has
    published that month; otherwise it is a data gap (NaN, interpolated if short).
    """
    s = df[df["variety"] == variety].set_index("date")[col]
    if s.empty:
        return s
    end = max(s.index.max(), published.max()) if published is not None and len(published) else s.index.max()
    idx = pd.date_range(s.index.min(), end, freq="MS")
    s = s.reindex(idx)
    if col == "qty_t":
        if published is not None:
            s[s.isna() & idx.isin(published)] = 0.0
        else:
            s = s.fillna(0.0)
    return s.interpolate(limit=2, limit_area="inside")


__all__ = ["india", "india_destinations", "vietnam_mirror", "vietnam_destinations",
           "benin_imports_annual", "restriction_flag", "to_ts", "INDIA_VARIETIES"]


MANUAL_VN = "vietnam_varieties.csv"


def vietnam_manual() -> pd.DataFrame:
    """Hand-entered Vietnamese variety figures (from Vietnam Customs / VFA monthly reports).

    File: data/vietnam_varieties.csv, columns:
      month (YYYY-MM), variety (e.g. Jasmine, ST25, OM5451, White 5%, Glutinous),
      destination (country or WORLD), qty_t, value_usd (optional), source (free text)
    """
    from .config import DATA_DIR
    p = DATA_DIR / MANUAL_VN
    if not p.exists():
        return pd.DataFrame()
    df = pd.read_csv(p, dtype={"month": str})
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["month"].str[:7] + "-01", errors="coerce")
    df["destination"] = df["destination"].fillna("WORLD").str.upper()
    df["qty_t"] = pd.to_numeric(df["qty_t"], errors="coerce")
    df["value_usd"] = pd.to_numeric(df.get("value_usd"), errors="coerce")
    df["usd_per_t"] = df["value_usd"] / df["qty_t"]
    return df.dropna(subset=["date", "qty_t"])


# ------------------------------------------------------------------ FOB prices
# India publishes value in US$ million to 2 decimals (US$10,000 steps), so a price per
# tonne is only reliable for lots big enough that rounding doesn't matter. At 500 t and
# ~US$400/t (US$200,000) the rounding error is at most ±2.5%.
DEFAULT_MIN_LOT_T = 500


def india_unit_values(min_lot_t: float = DEFAULT_MIN_LOT_T, varieties=None,
                      importers=None) -> pd.DataFrame:
    """One row per month x variety x destination with its FOB price (US$/t).
    Only destination-months shipping at least `min_lot_t` tonnes are kept."""
    df = store.load_trade(source="tradestat")
    df = df[(df["importer"] != "WORLD") & ~df["period"].str.endswith("-13")]
    if varieties:
        df = df[df["variety"].isin(list(varieties))]
    if importers:
        df = df[df["importer"].isin(list(importers))]
    g = df.groupby(["period", "variety", "importer"], as_index=False)[["qty_t", "value_usd"]].sum(min_count=1)
    g = g[(g["qty_t"] >= min_lot_t) & (g["value_usd"] > 0)]
    g["fob_usd_t"] = g["value_usd"] / g["qty_t"]
    g["date"] = pd.to_datetime(g["period"] + "-01")
    return g.reset_index(drop=True)


def fob_range(uv: pd.DataFrame, by: list[str], over: str = "importer", trim: float = 0.0) -> pd.DataFrame:
    """Weighted-average, minimum and maximum FOB within each group.

    by=["period", "variety"]: the range across destination markets each month.
    by=["importer", "variety"]: a market's range across months.
    Columns: fob_avg, fob_min, fob_max, min_at, max_at (the market or month where the
    min/max occurred), n (how many prices were compared), qty_t, value_usd.
    trim=0.1 uses the 10th and 90th percentiles instead of the absolute extremes, so
    one odd shipment (e.g. small retail packs to Europe) doesn't set the range.
    """
    if uv.empty:
        return pd.DataFrame(columns=by + ["fob_avg", "fob_min", "fob_max", "min_at", "max_at", "n", "qty_t", "value_usd"])
    rows = []
    for key, d in uv.groupby(by):
        key = key if isinstance(key, tuple) else (key,)
        p = d["fob_usd_t"]
        lo, hi = (p.quantile(trim), p.quantile(1 - trim)) if trim and len(d) >= 3 else (p.min(), p.max())
        imin, imax = (p - lo).abs().idxmin(), (p - hi).abs().idxmin()
        rows.append(dict(zip(by, key), fob_avg=d["value_usd"].sum() / d["qty_t"].sum(),
                         fob_min=lo, fob_max=hi,
                         min_at=d.at[imin, over], max_at=d.at[imax, over], n=len(d),
                         qty_t=d["qty_t"].sum(), value_usd=d["value_usd"].sum()))
    out = pd.DataFrame(rows)
    if "period" in by:
        out["date"] = pd.to_datetime(out["period"] + "-01")
        out = out.sort_values("date")
    return out


def vietnam_unit_values(min_lot_t: float = DEFAULT_MIN_LOT_T) -> pd.DataFrame:
    """Vietnam prices as declared by each importer (mostly CIF, i.e. including freight)."""
    df = store.load_trade(source="comtrade_mirror", exporter="VIETNAM")
    df = df[~df["period"].str.endswith("-13")]
    g = df.groupby(["period", "variety", "importer"], as_index=False)[["qty_t", "value_usd"]].sum(min_count=1)
    g = g[(g["qty_t"] >= min_lot_t) & (g["value_usd"] > 0)]
    g["fob_usd_t"] = g["value_usd"] / g["qty_t"]   # name kept for reuse; this is CIF-basis
    g["date"] = pd.to_datetime(g["period"] + "-01")
    return g.reset_index(drop=True)
