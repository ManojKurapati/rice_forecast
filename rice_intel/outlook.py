"""The standard set of forecasts the team looks at, and an Excel export."""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import forecast as fc
from . import series
from .config import HOME_MARKET
from .varieties import BROKEN, INDIA_VARIETIES, MILLED_ALL, PARBOILED, WHITE

TOTAL = "All rice (excl. basmati)"


@dataclass(frozen=True)
class Spec:
    key: str
    label: str
    exporter: str     # INDIA | VIETNAM
    market: str       # importer or WORLD
    variety: str
    kind: str         # volume | price


def catalog(market: str = HOME_MARKET) -> list[Spec]:
    m = market.title()
    out = []
    for v in [TOTAL] + INDIA_VARIETIES:
        out.append(Spec(f"in-{market}-{v}", f"India → {m}: {v}", "INDIA", market, v, "volume"))
    for v in [TOTAL, PARBOILED, WHITE, BROKEN]:
        out.append(Spec(f"in-W-{v}", f"India → world: {v}", "INDIA", "WORLD", v, "volume"))
    for v in [PARBOILED, WHITE, BROKEN]:
        out.append(Spec(f"in-P-{v}", f"India export price (FOB): {v}", "INDIA", "WORLD", v, "price"))
    for v in [PARBOILED, WHITE, BROKEN]:
        out.append(Spec(f"in-Pmin-{v}", f"India FOB min (cheapest market): {v}", "INDIA", "WORLD", v, "fob_min"))
        out.append(Spec(f"in-Pmax-{v}", f"India FOB max (dearest market): {v}", "INDIA", "WORLD", v, "fob_max"))
    for v in [PARBOILED, WHITE]:
        out.append(Spec(f"in-P{market}-{v}", f"India FOB price to {m}: {v}", "INDIA", market, v, "price"))
    for v in [MILLED_ALL, BROKEN]:
        out.append(Spec(f"vn-W-{v}", f"Vietnam → importers that report monthly: {v}", "VIETNAM", "WORLD", v, "volume"))
    out.append(Spec("vn-P-milled", f"Vietnam milled rice, importers' declared price (CIF)",
                    "VIETNAM", "WORLD", MILLED_ALL, "price"))
    return out


def history(spec: Spec, min_lot_t: float = series.DEFAULT_MIN_LOT_T, trim: float = 0.0) -> pd.Series:
    if spec.kind in ("fob_min", "fob_max"):
        uv = series.india_unit_values(min_lot_t, varieties=[spec.variety])
        r = series.fob_range(uv, ["period", "variety"], trim=trim)
        if r.empty:
            return pd.Series(dtype=float)
        s = r.set_index("date")[spec.kind]
        return s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="MS")).interpolate(limit=2, limit_area="inside")
    if spec.exporter == "INDIA":
        df = series.india(spec.market)
    else:
        df, _, _ = series.vietnam_mirror(None if spec.market == "WORLD" else spec.market)
    if df is None or df.empty:
        return pd.Series(dtype=float)
    if spec.variety == TOTAL:
        df = df.groupby("date", as_index=False)[["qty_t", "value_usd"]].sum()
        df["variety"] = TOTAL
        df["usd_per_t"] = df["value_usd"] / df["qty_t"]
    col = "qty_t" if spec.kind == "volume" else "usd_per_t"
    pub = series.published_months() if spec.exporter == "INDIA" else None
    s = series.to_ts(df, spec.variety, col, pub)
    if spec.kind == "volume" and spec.exporter == "INDIA":
        # don't let a brand-new 2025 code look like a series that started from zero
        s = s[s.index >= s[s > 0].index.min()] if (s > 0).any() else s
    return s


def model_kind(spec: Spec) -> str:
    return "volume" if spec.kind == "volume" else "price"


def run(spec: Spec, horizon: int = 6, min_lot_t: float = series.DEFAULT_MIN_LOT_T,
        trim: float = 0.0) -> fc.Result | None:
    y = history(spec, min_lot_t, trim)
    if y.empty:
        return None
    restr = None
    if spec.exporter == "INDIA" and spec.kind == "volume" and spec.variety != TOTAL:
        restr = series.restriction_flag(spec.variety, y.index)
    return fc.forecast(y, horizon=horizon, kind=model_kind(spec), restriction=restr)


def run_all(market: str = HOME_MARKET, horizon: int = 6, progress=print,
            min_lot_t: float = series.DEFAULT_MIN_LOT_T, trim: float = 0.0):
    results = {}
    for s in catalog(market):
        try:
            results[s.key] = (s, run(s, horizon, min_lot_t, trim))
        except Exception as e:  # one bad series shouldn't stop the report
            progress(f"  ! {s.label}: {e}")
            results[s.key] = (s, None)
    return results


def range_of(f: pd.DataFrame, kind: str, z: float = 1.2816):
    """80% range for the total (volumes) or average (prices) over the horizon.
    Monthly ranges can't simply be added up; we combine their spreads instead,
    treating months as independent (an approximation)."""
    width = (f["hi80"] - f["lo80"]) / (2 * z)
    if kind == "volume":
        sd = float(np.sqrt((width ** 2).sum()))
        return max(0.0, f["mean"].sum() - z * sd), f["mean"].sum() + z * sd
    sd = float(np.sqrt((width ** 2).sum())) / len(f)
    return f["mean"].mean() - z * sd, f["mean"].mean() + z * sd


def summary_table(results) -> pd.DataFrame:
    rows = []
    for spec, r in results.values():
        if r is None:
            continue
        f, h = r.forecast, r.history
        n = len(f)
        last_year = h.reindex(f.index - pd.DateOffset(years=1))
        unit = "tonnes (total)" if spec.kind == "volume" else "US$/t (average)"
        kind = model_kind(spec)
        agg = (lambda x: x.sum()) if kind == "volume" else (lambda x: x.mean())
        nxt, ly = agg(f["mean"]), agg(last_year.dropna()) if last_year.notna().all() else None
        lo, hi = range_of(f, kind)
        rows.append({
            "series": spec.label, "key": spec.key, "kind": spec.kind, "variety": spec.variety,
            "market": spec.market, "exporter": spec.exporter, "unit": unit,
            "last_month": h.index[-1].strftime("%Y-%m"), "last_actual": round(h.iloc[-1]),
            "horizon": n, "next": round(nxt),
            "same_months_last_year": round(ly) if ly else None,
            "change_vs_last_year": (nxt / ly - 1) if ly else None,
            "low_80": round(lo), "high_80": round(hi), "model": r.model,
            "backtest_accuracy": r.accuracy,
        })
    return pd.DataFrame(rows)


DISPLAY = {"series": "Series", "unit": "Unit", "last_month": "Last actual month",
           "last_actual": "Last actual", "next": "Forecast (next months)",
           "same_months_last_year": "Same months last year",
           "change_vs_last_year": "Change vs last year", "low_80": "Low (80%)",
           "high_80": "High (80%)", "model": "Model", "backtest_accuracy": "Backtest accuracy"}


def to_excel(results, path):
    summ = summary_table(results)[list(DISPLAY)].rename(columns=DISPLAY)
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        summ.to_excel(xw, sheet_name="Outlook", index=False)
        monthly = []
        for spec, r in results.values():
            if r is None:
                continue
            d = r.forecast.drop(columns="sd").round(0).rename_axis("month").reset_index()
            d.insert(0, "series", spec.label)
            monthly.append(d)
        pd.concat(monthly).to_excel(xw, sheet_name="Monthly forecasts", index=False)
        hist = []
        for spec, r in results.values():
            if r is None:
                continue
            d = r.history.rename("actual").rename_axis("month").reset_index()
            d.insert(0, "series", spec.label)
            hist.append(d)
        pd.concat(hist).to_excel(xw, sheet_name="History", index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = min(
                    60, max(10, max(len(str(c.value or "")) for c in col[:200]) + 2))
        ws = xw.book["Outlook"]
        pct_cols = [i + 1 for i, c in enumerate(summ.columns) if c in ("Change vs last year", "Backtest accuracy")]
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.column in pct_cols:
                    c.number_format = "0%"
                elif isinstance(c.value, (int, float)):
                    c.number_format = "#,##0"
    return path
