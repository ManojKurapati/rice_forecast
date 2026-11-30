"""Rice Import Watch — interactive dashboard.   Run:  streamlit run app.py

Every chart is clickable: click a bar, segment or point to drill into it. Use the
sidebar to change markets, varieties, dates, grouping and the FOB price rules, and the
Forecasts & scenarios tab to type in your own numbers.
"""
import io
from datetime import date

import pandas as pd
import streamlit as st

from rice_intel import charts, explore, outlook, series, store
from rice_intel.config import FOCUS_MARKETS, HOME_MARKET, WORLD_BANK_CMO_URL
from rice_intel.varieties import (BROKEN, EXCLUDED_CODES, INDIA_CODES, INDIA_RESTRICTIONS,
                                  INDIA_VARIETIES, MILLED_ALL, PARBOILED, WHITE)

st.set_page_config(page_title="Rice Import Watch", page_icon="🌾", layout="wide")

EVENTS = [
    ("2019-08", "2020-12", "Nigeria closes land borders (hits Benin re-exports)"),
    ("2022-09", "2025-03", "India bans broken-rice exports"),
    ("2023-07", "2024-09", "India bans white non-basmati exports"),
    ("2023-08", "2024-10", "India 20% duty on parboiled"),
]


# ------------------------------------------------------------------ formatting
def fmt_t(x):
    if x is None or pd.isna(x):
        return "–"
    return f"{x / 1e6:,.2f} Mt" if abs(x) >= 1e6 else f"{x / 1e3:,.1f} kt" if abs(x) >= 1e4 else f"{x:,.0f} t"


def fmt_usd(x):
    return "–" if x is None or pd.isna(x) else f"${x:,.0f}/t"


def pct(x):
    return "–" if x is None or pd.isna(x) else f"{x:+.0%}"


NUM = st.column_config.NumberColumn
COLS = {
    "qty_t": NUM("Tonnes", format="localized"), "value_usd": NUM("Value (US$)", format="localized"),
    "fob_avg": NUM("FOB avg (US$/t)", format="%.0f"), "fob_min": NUM("FOB min (US$/t)", format="%.0f"),
    "fob_max": NUM("FOB max (US$/t)", format="%.0f"), "share": NUM("Share", format="percent"),
    "fob_usd_t": NUM("FOB (US$/t)", format="%.0f"), "n": NUM("Prices compared", format="%d"),
    "importer": "Market", "variety": "Variety", "bucket": "Period", "min_at": "Cheapest", "max_at": "Dearest",
}


def selected(event, field=None):
    """customdata (or a field) of the first clicked point in a plotly selection event."""
    try:
        pts = event.selection.points
    except AttributeError:
        pts = (event or {}).get("selection", {}).get("points", []) if isinstance(event, dict) else []
    if not pts:
        return None
    p = pts[0]
    return p.get(field) if field else p.get("customdata")


# ------------------------------------------------------------------ cached data
@st.cache_data(ttl=3600, show_spinner=False)
def load_india():
    return explore.india_trade()


@st.cache_data(ttl=3600, show_spinner=False)
def load_uv(min_lot):
    return series.india_unit_values(min_lot)


@st.cache_data(ttl=3600, show_spinner=False)
def load_vn():
    return series.vietnam_mirror()


@st.cache_data(ttl=3600, show_spinner=False)
def load_vn_uv(min_lot):
    return series.vietnam_unit_values(min_lot)


@st.cache_data(ttl=3600, show_spinner="Running forecasts (testing several models on the past year)…")
def run_forecast(key, market, horizon, min_lot, trim):
    spec = next(s for s in outlook.catalog(market) if s.key == key)
    return outlook.run(spec, horizon, min_lot, trim)


@st.cache_data(ttl=3600, show_spinner="Running all forecasts… (about 30 seconds the first time)")
def run_all(market, horizon, min_lot, trim):
    res = outlook.run_all(market, horizon, progress=lambda *_: None, min_lot_t=min_lot, trim=trim)
    return res, outlook.summary_table(res)


# ------------------------------------------------------------------ sidebar
fr = store.freshness()
with st.sidebar:
    st.title("🌾 Rice Import Watch")
    st.caption("India & Vietnam non-basmati rice exports from official government data, with forecasts.")
    if fr.empty:
        st.info("No data yet. Click **Download latest data** below.")
    else:
        india_all = load_india()
        months = sorted(india_all.loc[india_all["importer"] == "WORLD", "period"].unique())
        markets = sorted(set(FOCUS_MARKETS) | set(india_all["importer"].unique()) - {"WORLD"})
        market = st.selectbox("Focus market", markets, index=markets.index(HOME_MARKET) if HOME_MARKET in markets else 0,
                              help="Any country India ships to. Your West African markets are listed in config.py.")
        varieties = st.multiselect("Varieties", INDIA_VARIETIES, default=INDIA_VARIETIES,
                                   help="Basmati is excluded from this tool.") or INDIA_VARIETIES
        default_start = max(months[0], f"{int(months[-1][:4]) - 3}-01")
        start, end = st.select_slider("Period", options=months, value=(default_start, months[-1]))
        freq_label = st.segmented_control("Group by", list(explore.FREQS), default="Month") or "Month"
        freq = explore.FREQS[freq_label]
        with st.expander("FOB price rules", expanded=False):
            min_lot = st.number_input("Ignore shipments smaller than (tonnes)", 0, 20000, series.DEFAULT_MIN_LOT_T, 100,
                                      help="India rounds values to US$10,000, which distorts the price per tonne of small lots.")
            range_type = st.radio("FOB min / max means", ["Absolute lowest & highest", "10th–90th percentile (ignore outliers)"])
            trim = 0.1 if range_type.startswith("10th") else 0.0
        horizon = st.slider("Forecast months ahead", 3, 12, 6)
    st.divider()
    if not fr.empty:
        for _, r in fr.iterrows():
            src = {"tradestat": "India (TradeStat)", "comtrade_mirror": "Vietnam (importer data)"}.get(r["source"], r["source"])
            st.caption(f"{src}: data to **{r['last_month']}**")
    if st.button("⟳ Download latest data", width="stretch",
                 help="Fetches new months from the government portals (a few minutes)."):
        from rice_intel.sources import comtrade, tradestat, worldbank
        log, msgs = st.empty(), []

        def p(m):
            msgs.append(m)
            log.code("\n".join(msgs[-6:]))
        with st.spinner("Downloading…"):
            _, errs = tradestat.update(progress=p)
            for fn in (comtrade.update_vietnam_mirror, comtrade.update_annual, worldbank.update):
                try:
                    fn(progress=p)
                except Exception as e:  # keep the app usable whatever a portal does
                    errs.append(str(e))
        st.cache_data.clear()
        (st.warning if errs else st.success)(f"Done with {len(errs)} problem(s)." + ("\n\n" + "\n".join(errs[:5]) if errs else ""))

if fr.empty:
    st.stop()

M = market.title()
india_all = load_india()
uv_all = load_uv(min_lot)
uv = uv_all[uv_all["variety"].isin(varieties)]
last_period = months[-1]
last_date = pd.Timestamp(last_period + "-01")

st.markdown(f"### Rice Import Watch · {M}")
st.caption(f"Non-basmati rice · {', '.join(varieties)} · {start} to {end} · grouped by {freq_label.lower()} · "
           f"latest official month **{last_date:%B %Y}**. Click any bar or point to drill into it.")

tab_over, tab_vol, tab_fob, tab_mkt, tab_vn, tab_fc, tab_x, tab_src = st.tabs(
    ["Overview", "Volumes", "FOB prices", f"{M} market", "Vietnam", "Forecasts & scenarios", "Data explorer", "Sources"])


def ytd(df, imp, year, upto, vs):
    x = df[(df["importer"] == imp) & df["variety"].isin(vs) & (df["period"].str[:4] == str(year)) &
           (df["period"].str[5:7].astype(int) <= upto)]
    return x["qty_t"].sum()


# ================================================================== OVERVIEW
with tab_over:
    y, m = last_date.year, last_date.month
    c = st.columns(4)
    a, b = ytd(india_all, market, y, m, varieties), ytd(india_all, market, y - 1, m, varieties)
    c[0].metric(f"India → {M}, Jan–{last_date:%b} {y}", fmt_t(a), pct(a / b - 1 if b else None),
                help="Selected varieties. Change vs the same months last year.")
    a2, b2 = ytd(india_all, "WORLD", y, m, varieties), ytd(india_all, "WORLD", y - 1, m, varieties)
    c[1].metric(f"India → all markets, Jan–{last_date:%b} {y}", fmt_t(a2), pct(a2 / b2 - 1 if b2 else None))
    share = a / a2 if a2 else None
    c[2].metric(f"{M}'s share of India's exports", "–" if share is None else f"{share:.1%}")
    mk_uv = uv[(uv["importer"] == market) & (uv["period"] == last_period)]
    mk_price = mk_uv["value_usd"].sum() / mk_uv["qty_t"].sum() if not mk_uv.empty else None
    c[3].metric(f"Avg FOB to {M}, {last_date:%b %Y}", fmt_usd(mk_price))

    st.markdown(f"#### FOB prices this month ({last_date:%B %Y}) — across all of India's markets")
    fob_now = series.fob_range(uv[uv["period"] == last_period], ["variety"], trim=trim)
    if not fob_now.empty:
        mk = uv[(uv["importer"] == market) & (uv["period"] == last_period)].set_index("variety")["fob_usd_t"]
        fob_now[f"To {M}"] = fob_now["variety"].map(mk)
        fob_now["min_at"] = fob_now["min_at"].str.title()
        fob_now["max_at"] = fob_now["max_at"].str.title()
        fob_now["qty_t"] = fob_now["qty_t"].round(0)
        st.dataframe(fob_now[["variety", "fob_min", "min_at", "fob_avg", "fob_max", "max_at", f"To {M}", "n", "qty_t"]],
                     hide_index=True, width="stretch",
                     column_config={**COLS, f"To {M}": NUM(f"FOB to {M} (US$/t)", format="%.0f")})
        st.caption(f"Minimum and maximum are the cheapest and dearest destination that month "
                   f"({range_type.lower()}, shipments ≥ {min_lot:,} t). Change these rules in the sidebar.")

    st.markdown(f"#### Outlook: next {horizon} months")
    res, summ = run_all(market, horizon, min_lot, trim)
    view = summ[(summ["last_actual"].fillna(0) > 0) &
                (summ["variety"].isin(varieties + [outlook.TOTAL, MILLED_ALL]))].copy()
    groups = st.pills("Show", ["Volumes", "FOB avg", "FOB min / max", "Vietnam"],
                      default=["Volumes", "FOB avg", "FOB min / max"], selection_mode="multi", key="ov_groups") or []
    keep = ((view["kind"] == "volume") & (view["exporter"] == "INDIA") & ("Volumes" in groups)) | \
           ((view["kind"] == "price") & (view["exporter"] == "INDIA") & ("FOB avg" in groups)) | \
           (view["kind"].isin(["fob_min", "fob_max"]) & ("FOB min / max" in groups)) | \
           ((view["exporter"] == "VIETNAM") & ("Vietnam" in groups))
    view = view[keep]
    st.dataframe(
        view[["series", "unit", "last_actual", "next", "same_months_last_year", "change_vs_last_year",
              "low_80", "high_80", "model", "backtest_accuracy"]],
        hide_index=True, width="stretch",
        column_config={"series": "Series", "unit": "Unit", "last_actual": NUM("Last month", format="localized"),
                       "next": NUM(f"Next {horizon} months", format="localized"),
                       "same_months_last_year": NUM("Same months last year", format="localized"),
                       "change_vs_last_year": NUM("Change", format="percent"),
                       "low_80": NUM("Low (80%)", format="localized"), "high_80": NUM("High (80%)", format="localized"),
                       "model": "Model",
                       "backtest_accuracy": st.column_config.ProgressColumn("Accuracy", min_value=0, max_value=1, format="percent",
                                                                            help="How close the model came, month by month, over the past year.")})
    st.caption("Open **Forecasts & scenarios** to chart any line, change the numbers, and work out landed cost.")
    buf = io.BytesIO()
    outlook.to_excel(res, buf)
    st.download_button("⬇ Download outlook workbook (Excel)", buf.getvalue(),
                       f"rice_outlook_{market.lower()}_{date.today()}.xlsx")


# ================================================================== VOLUMES
with tab_vol:
    dest_opts = ["WORLD", market] + [x for x in FOCUS_MARKETS if x != market]
    dest = st.selectbox("Shipments to", dest_opts, format_func=lambda x: "All markets" if x == "WORLD" else x.title(), key="vol_dest")
    vol = explore.volumes(india_all, freq, dest, varieties, start, end)
    ev = st.plotly_chart(charts.stacked_volumes(vol, f"India → {'all markets' if dest == 'WORLD' else dest.title()}: "
                                                     f"tonnes per {freq_label.lower()} — click a segment to drill in"),
                         width="stretch", on_select="rerun", selection_mode="points", key="vol_chart")
    pick = selected(ev)
    if pick:
        b, v = pick[0], pick[1]
        st.markdown(f"##### Drill-down: {v}, {b}" + ("" if dest == "WORLD" else f", {dest.title()}"))
        if dest == "WORLD":
            dd = explore.destinations(india_all, [v], freq=freq, b=b, min_lot_t=min_lot)
            c1, c2 = st.columns([3, 2])
            c1.plotly_chart(charts.ranking(dd, "importer", "qty_t",
                                           f"Where the {v.lower()} went", highlight={M}, unit=" t"),
                            width="stretch", key="vol_drill_rank")
            c2.dataframe(dd[["importer", "qty_t", "share", "fob_avg", "fob_min", "fob_max"]], hide_index=True,
                         width="stretch", column_config=COLS, height=420)
        else:
            cs = explore.codes_split(india_all, v, dest, b, freq)
            st.dataframe(cs[["hs_code", "description", "qty_t", "value_usd", "fob_avg"]], hide_index=True,
                         width="stretch", column_config={**COLS, "hs_code": "Customs code", "description": "Description"})
    else:
        st.caption("Tip: click any coloured segment to see which markets took it, at what price.")

    st.markdown("#### Top destinations for the selected period")
    rank_var = st.multiselect("Varieties in ranking", varieties, default=[v for v in [PARBOILED] if v in varieties] or varieties,
                              key="rank_var")
    top = explore.destinations(india_all, rank_var, start, end, min_lot_t=min_lot)
    top_n = st.slider("How many markets", 5, 40, 15, key="top_n")
    ev2 = st.plotly_chart(charts.ranking(top, "importer", "qty_t",
                                         f"Thousand tonnes, {start} to {end} — click a market", highlight={M}, n=top_n, unit=" t"),
                          width="stretch", on_select="rerun", selection_mode="points", key="rank_chart")
    pick2 = selected(ev2)
    if pick2:
        mk = pick2.upper()
        st.markdown(f"##### Drill-down: {pick2}")
        mv = explore.volumes(india_all, freq, mk, varieties, start, end)
        c1, c2 = st.columns(2)
        c1.plotly_chart(charts.stacked_volumes(mv, f"India → {pick2} by variety"), width="stretch", key="rank_drill_vol")
        muv = uv[uv["importer"] == mk]
        fb = explore.fob_by_bucket(muv, freq, 0.0, start, end)
        if not fb.empty:
            c2.plotly_chart(charts.fob_bands(fb, f"FOB to {pick2}: avg, min and max per {freq_label.lower()}",
                                             show_band=freq != "M"), width="stretch", key="rank_drill_fob")
        else:
            c2.info("No shipments big enough to give a reliable price in this period.")
    with st.expander("All destinations as a table"):
        st.dataframe(top, hide_index=True, width="stretch", column_config=COLS)


# ================================================================== FOB PRICES
with tab_fob:
    st.markdown("#### India FOB price per tonne: average (line) with minimum–maximum range (shaded)")
    st.caption(f"Each month, every market that took at least {min_lot:,} t has a price (export value ÷ tonnes). "
               f"Min and max are the cheapest and dearest of those ({range_type.lower()}). "
               "With quarter or year grouping the range covers every market-month in it. Click a point to see every market's price.")
    fob_v = st.multiselect("Varieties", varieties, default=[v for v in (PARBOILED, WHITE) if v in varieties] or varieties, key="fob_v")
    fb = explore.fob_by_bucket(uv[uv["variety"].isin(fob_v)], freq, trim, start, end)
    ev3 = st.plotly_chart(charts.fob_bands(fb, "US$ per tonne, FOB India"), width="stretch",
                          on_select="rerun", selection_mode="points", key="fob_chart")
    pick3 = selected(ev3)
    if pick3:
        b, v = pick3[0], pick3[1]
        d = uv[(uv["variety"] == v) & explore.in_bucket(uv["period"], b, freq)]
        d = d.groupby("importer", as_index=False)[["qty_t", "value_usd"]].sum()
        d["fob_usd_t"] = d["value_usd"] / d["qty_t"]
        d["importer"] = d["importer"].str.title()
        d["qty_t"] = d["qty_t"].round(0)
        st.markdown(f"##### Every market's FOB price: {v}, {b}")
        c1, c2 = st.columns([3, 2])
        c1.plotly_chart(charts.price_dots(d, f"{len(d)} markets, cheapest to dearest", highlight={M}),
                        width="stretch", key="fob_drill")
        c2.dataframe(d.sort_values("fob_usd_t")[["importer", "fob_usd_t", "qty_t"]], hide_index=True,
                     width="stretch", column_config=COLS, height=440)
    st.markdown("#### FOB min / avg / max table")
    tbl = fb[["bucket", "variety", "fob_min", "min_at", "fob_avg", "fob_max", "max_at", "n", "qty_t"]].copy()
    for col in ("min_at", "max_at"):
        tbl[col] = tbl[col].astype(str).str.title()
    st.dataframe(tbl.sort_values(["bucket", "variety"], ascending=[False, True]), hide_index=True,
                 width="stretch", column_config=COLS)

    st.markdown("#### Compare markets")
    cmp_m = st.multiselect("Markets", sorted(uv["importer"].unique()),
                           default=[x for x in [market, "TOGO", "COTE D' IVOIRE", "GUINEA"] if x in set(uv["importer"])][:4],
                           format_func=str.title, key="cmp_m")
    cmp_v = st.selectbox("Variety", varieties, key="cmp_v")
    cu = uv[(uv["importer"].isin(cmp_m)) & (uv["variety"] == cmp_v) & (uv["period"] >= start) & (uv["period"] <= end)]
    cu = cu.assign(bucket=explore.bucket(cu["period"], freq))
    cg = cu.groupby(["bucket", "importer"], as_index=False)[["qty_t", "value_usd"]].sum()
    cg["fob"] = cg["value_usd"] / cg["qty_t"]
    cg["importer"] = cg["importer"].str.title()
    if not cg.empty:
        st.plotly_chart(charts.lines(cg.sort_values("bucket"), "bucket", "fob", "importer",
                                     f"{cmp_v}: average FOB by market", "US$ per tonne"),
                        width="stretch", key="cmp_chart")
        summ_m = cu.groupby("importer").agg(fob_min=("fob_usd_t", "min"), fob_max=("fob_usd_t", "max"),
                                            qty_t=("qty_t", "sum"), value_usd=("value_usd", "sum")).reset_index()
        summ_m["fob_avg"] = summ_m["value_usd"] / summ_m["qty_t"]
        summ_m["importer"] = summ_m["importer"].str.title()
        summ_m["qty_t"] = summ_m["qty_t"].round(0)
        st.dataframe(summ_m[["importer", "fob_min", "fob_avg", "fob_max", "qty_t"]], hide_index=True,
                     width="stretch", column_config=COLS)
        st.caption("Min and max here are the lowest and highest monthly price for each market in the selected period.")

    show_wb = st.toggle("Show World Bank benchmark prices (Thai 5%, Vietnam 5%)", key="wb")
    if show_wb:
        wb = store.load_prices()
        if wb.empty:
            st.info("No benchmark prices downloaded.")
        else:
            wb = wb[(wb["period"] >= start) & (wb["period"] <= end)]
            st.plotly_chart(charts.lines(wb, "period", "usd_t", "series", "World Bank benchmark export prices", "US$ per tonne"),
                            width="stretch", key="wb_chart")
            st.caption(f"Latest benchmark month: {wb['period'].max() if not wb.empty else '–'}. "
                       "The World Bank file link needs updating monthly (see README).")


# ================================================================== FOCUS MARKET
with tab_mkt:
    st.markdown(f"#### India → {M}")
    mv = explore.volumes(india_all, freq, market, varieties, start, end)
    ev4 = st.plotly_chart(charts.stacked_volumes(mv, f"Tonnes per {freq_label.lower()} — click a segment for customs-code detail"),
                          width="stretch", on_select="rerun", selection_mode="points", key="mkt_chart")
    pick4 = selected(ev4)
    if pick4:
        cs = explore.codes_split(india_all, pick4[1], market, pick4[0], freq)
        st.dataframe(cs[["hs_code", "description", "qty_t", "value_usd", "fob_avg"]], hide_index=True,
                     width="stretch", column_config={**COLS, "hs_code": "Customs code", "description": "Description"})
    muv = uv[uv["importer"] == market]
    if freq == "M":
        st.caption(f"With monthly grouping {M} has one price per variety per month. Group by quarter or year to see "
                   "each period's lowest and highest monthly price.")
    fbm = explore.fob_by_bucket(muv, freq, 0.0, start, end)
    if not fbm.empty:
        st.plotly_chart(charts.fob_bands(fbm, f"FOB price to {M}: average with min–max", show_band=freq != "M"),
                        width="stretch", key="mkt_fob")
        t = fbm[["bucket", "variety", "fob_min", "fob_avg", "fob_max", "qty_t"]]
        st.dataframe(t.sort_values(["bucket", "variety"], ascending=[False, True]), hide_index=True,
                     width="stretch", column_config=COLS)

    bi = series.benin_imports_annual()
    if market == "BENIN" and not bi.empty:
        st.markdown("#### Benin's own customs records: imports by supplier (annual)")
        years = sorted(bi["year"].unique())
        yr = st.select_slider("Year", years, value=years[-1], key="bi_year")
        by = bi[bi["year"] == yr].groupby("exporter", as_index=False)[["qty_t", "value_usd"]].sum().sort_values("qty_t", ascending=False)
        by["cif_usd_t"] = by["value_usd"] / by["qty_t"]
        by["qty_t"] = by["qty_t"].round(0)
        c1, c2 = st.columns([3, 2])
        c1.plotly_chart(charts.ranking(by.assign(s=by["exporter"].str.title()), "s", "qty_t", f"Tonnes, {yr}",
                                       highlight={"India"}, n=10, unit=" t"), width="stretch", key="bi_chart")
        c2.dataframe(by[["exporter", "qty_t", "cif_usd_t"]].head(15), hide_index=True, width="stretch",
                     column_config={"exporter": "Shipped from", "qty_t": COLS["qty_t"],
                                    "cif_usd_t": NUM("Declared value (US$/t, CIF)", format="%.0f")})
        st.caption("Benin reports to UN Comtrade once a year (latest 2024). Its rice heading (HS 1006) includes the "
                   "small amount of basmati Benin buys; it can't be separated in this source.")

    st.markdown("#### Neighbouring markets")
    win = st.slider("Compare the last N months with the N before", 3, 24, 12, key="nb_win")
    lastN, prevN = months[-win:], months[-2 * win:-win]
    rows = []
    for mk in FOCUS_MARKETS:
        x = india_all[(india_all["importer"] == mk) & india_all["variety"].isin(varieties)]
        a, b = x[x["period"].isin(lastN)]["qty_t"].sum(), x[x["period"].isin(prevN)]["qty_t"].sum()
        u = uv[(uv["importer"] == mk) & uv["period"].isin(lastN)]
        rows.append({"Market": mk.title(), "Last N": a, "Previous N": b, "Change": a / b - 1 if b else None,
                     "fob_avg": u["value_usd"].sum() / u["qty_t"].sum() if not u.empty else None,
                     "fob_min": u["fob_usd_t"].min() if not u.empty else None,
                     "fob_max": u["fob_usd_t"].max() if not u.empty else None})
    nb = pd.DataFrame(rows).sort_values("Last N", ascending=False)
    st.dataframe(nb, hide_index=True, width="stretch",
                 column_config={"Last N": NUM(f"Last {win} months (t)", format="localized"),
                                "Previous N": NUM(f"Previous {win} months (t)", format="localized"),
                                "Change": NUM(format="percent"), **COLS})


# ================================================================== VIETNAM
with tab_vn:
    vdf, panel, note = load_vn()
    if vdf is None or vdf.empty:
        st.info("Vietnam data not downloaded yet.")
    else:
        st.caption("Vietnam doesn't publish downloadable per-country data and stopped reporting to UN Comtrade after 2023. "
                   "These are importing countries' records of what they bought from Vietnam. " + note)
        vv = vdf[(vdf["period"] >= start) & (vdf["period"] <= end)].copy()
        vv["bucket"] = explore.bucket(vv["period"], freq)
        vg = vv.groupby(["bucket", "variety"], as_index=False)[["qty_t", "value_usd"]].sum()
        ev5 = st.plotly_chart(charts.stacked_volumes(vg, "Vietnam rice exports recorded by importers — click to see buyers"),
                              width="stretch", on_select="rerun", selection_mode="points", key="vn_chart")
        pick5 = selected(ev5)
        allv = store.load_trade(source="comtrade_mirror", exporter="VIETNAM")
        allv = allv[~allv["period"].str.endswith("-13")]
        if pick5:
            d = allv[(allv["variety"] == pick5[1]) & explore.in_bucket(allv["period"], pick5[0], freq)]
            d = d.groupby("importer", as_index=False)[["qty_t", "value_usd"]].sum().sort_values("qty_t", ascending=False)
            d["fob_usd_t"] = d["value_usd"] / d["qty_t"]
            d["importer"] = d["importer"].str.title()
            d[["qty_t", "value_usd"]] = d[["qty_t", "value_usd"]].round(0)
            st.markdown(f"##### Buyers of Vietnamese {pick5[1].lower()}, {pick5[0]}")
            st.dataframe(d, hide_index=True, width="stretch",
                         column_config={**COLS, "fob_usd_t": NUM("Declared price (US$/t, CIF)", format="%.0f")})

        st.markdown("#### Vietnam prices declared by importers: average with min–max")
        vuv = load_vn_uv(min_lot)
        vfb = explore.fob_by_bucket(vuv, freq, trim, start, end)
        if not vfb.empty:
            st.plotly_chart(charts.fob_bands(vfb, "US$ per tonne (mostly CIF: includes freight to the buyer)"),
                            width="stretch", key="vn_fob")
            st.caption("Importers declare value including freight and insurance (CIF), so these run above Vietnam's FOB. "
                       "Min and max are the cheapest and dearest importer.")

        yrs = sorted(allv["period"].str[:4].unique())
        yr = st.select_slider("Buyers in year", yrs, value=yrs[-2] if len(yrs) > 1 else yrs[-1], key="vn_year")
        g = allv[allv["period"].str[:4] == yr].groupby("importer", as_index=False)["qty_t"].sum().sort_values("qty_t", ascending=False)
        g["c"] = g["importer"].str.title()
        st.plotly_chart(charts.ranking(g, "c", "qty_t", f"Biggest buyers of Vietnamese rice, {yr} (tonnes)",
                                       highlight={x.title() for x in FOCUS_MARKETS}, unit=" t"),
                        width="stretch", key="vn_rank")

    st.markdown("#### Vietnamese varieties (entered by hand)")
    man = series.vietnam_manual()
    if man.empty:
        st.info("Vietnam Customs and the Vietnam Food Association publish variety detail (Jasmine, ST25, OM5451, DT8, "
                "white 5%, glutinous…) in reports, not as a data feed. Add rows below and download the file, then save "
                "it as `data/vietnam_varieties.csv`.")
        man = pd.DataFrame([{"month": last_period, "variety": "White 5%", "destination": "WORLD",
                             "qty_t": None, "value_usd": None, "source": "VFA monthly report"}])
    edited = st.data_editor(man[["month", "variety", "destination", "qty_t", "value_usd", "source"]],
                            num_rows="dynamic", width="stretch", key="vn_manual")
    st.download_button("⬇ Download as vietnam_varieties.csv", edited.to_csv(index=False), "vietnam_varieties.csv")


# ================================================================== FORECASTS & SCENARIOS
with tab_fc:
    specs = [s for s in outlook.catalog(market) if s.variety in varieties + [outlook.TOTAL, MILLED_ALL]]
    kinds = {"Volumes": ["volume"], "FOB avg": ["price"], "FOB min": ["fob_min"], "FOB max": ["fob_max"]}
    ksel = st.segmented_control("Forecast", list(kinds), default="Volumes", key="fc_kind") or "Volumes"
    specs = [s for s in specs if s.kind in kinds[ksel]]
    spec = st.selectbox("Series", specs, format_func=lambda s: s.label, key="fc_series")
    res1 = run_forecast(spec.key, market, horizon, min_lot, trim) if spec else None
    if res1 is None:
        st.warning("Not enough history to forecast this series.")
    else:
        is_vol = spec.kind == "volume"
        unit = "tonnes / month" if is_vol else "US$ per tonne"
        f = res1.forecast
        st.markdown("##### Change the numbers")
        c1, c2, c3 = st.columns([1, 1, 2])
        adj = c1.slider("Adjust the whole forecast (%)", -50, 50, 0, 1, key="fc_adj",
                        help="Apply your own view on top of the model, e.g. -10% if you expect a weaker season.")
        show_restr = c2.toggle("India restricts exports again", key="fc_restr", disabled=res1.scenario is None,
                               help="Re-applies the effect of India's 2022–24 bans/duties, estimated from history.")
        c3.caption("Or type over any month in the table below. Totals and the chart update as you edit.")
        base = f["mean"] * (1 + adj / 100)
        if show_restr and res1.scenario is not None:
            base = res1.scenario["mean"] * (1 + adj / 100)
        edit_df = pd.DataFrame({"Month": f.index.strftime("%b %Y"), "Model": f["mean"].round(0),
                                "Low 80%": f["lo80"].round(0), "High 80%": f["hi80"].round(0),
                                "Your number": base.round(0).values})
        edited = st.data_editor(edit_df, hide_index=True, width="stretch", disabled=["Month", "Model", "Low 80%", "High 80%"],
                                column_config={c: NUM(format="localized") for c in ["Model", "Low 80%", "High 80%", "Your number"]},
                                key=f"fc_edit_{spec.key}_{adj}_{show_restr}_{horizon}")
        yours = pd.Series(edited["Your number"].astype(float).values, index=f.index)
        changed = not yours.round(0).equals(f["mean"].round(0))
        st.plotly_chart(charts.forecast_chart(res1.history, f, spec.label, unit,
                                              scenario=yours if changed else None,
                                              restriction=res1.scenario if (show_restr and res1.scenario is not None) else None),
                        width="stretch", key="fc_chart")
        lo, hi = outlook.range_of(f, "volume" if is_vol else "price")
        k = st.columns(4)
        agg = (lambda s: s.sum()) if is_vol else (lambda s: s.mean())
        fmt = fmt_t if is_vol else fmt_usd
        k[0].metric(f"Model, next {horizon} months {'total' if is_vol else 'average'}", fmt(agg(f["mean"])))
        k[1].metric("Likely range (80%)", f"{fmt(lo)} – {fmt(hi)}")
        k[2].metric("Your scenario", fmt(agg(yours)), pct(agg(yours) / agg(f["mean"]) - 1) if agg(f["mean"]) else None)
        k[3].metric("Model used", res1.model, help="Chosen automatically: smallest error when replaying the last 12 months.")
        for n in res1.notes:
            st.warning(n)
        st.download_button("⬇ Download this scenario (CSV)", edited.to_csv(index=False), f"scenario_{spec.key}.csv")
        with st.expander("How accurate has this model been?"):
            sc = pd.DataFrame([(m_, 1 - v_ if pd.notna(v_) else None) for m_, v_ in res1.scores.items()],
                              columns=["Model", "Accuracy"]).sort_values("Accuracy", ascending=False)
            st.dataframe(sc, hide_index=True, width="stretch",
                         column_config={"Accuracy": st.column_config.ProgressColumn(min_value=0, max_value=1, format="percent")})
            if spec.exporter == "INDIA" and spec.variety in INDIA_RESTRICTIONS and is_vol:
                st.caption("Policy periods the model knows about: " +
                           "; ".join(f"{a_}→{b_}: {t_}" for a_, b_, t_ in INDIA_RESTRICTIONS[spec.variety]))

    st.divider()
    st.markdown(f"#### Landed cost in {M}: FOB min, avg and max")
    st.caption("Start from India's FOB prices and add your own costs. The numbers below are example assumptions; "
               "replace them with your freight and clearing quotes.")
    lc_v = st.selectbox("Variety", [v for v in (PARBOILED, WHITE, BROKEN) if v in varieties] or varieties, key="lc_v")
    basis = st.radio("FOB basis", ["Latest month (actual)", f"Forecast, next {horizon} months (average)"], horizontal=True, key="lc_basis")
    if basis.startswith("Latest"):
        now = series.fob_range(uv[(uv["period"] == last_period) & (uv["variety"] == lc_v)], ["variety"], trim=trim)
        mk = uv[(uv["period"] == last_period) & (uv["variety"] == lc_v) & (uv["importer"] == market)]["fob_usd_t"]
        fob_vals = {"FOB min": now["fob_min"].iloc[0] if not now.empty else None,
                    "FOB avg": now["fob_avg"].iloc[0] if not now.empty else None,
                    "FOB max": now["fob_max"].iloc[0] if not now.empty else None,
                    f"FOB to {M}": mk.iloc[0] if not mk.empty else None}
    else:
        def fc_avg(kind):
            s = next((s for s in outlook.catalog(market) if s.kind == kind and s.variety == lc_v and s.market == "WORLD"), None)
            r = run_forecast(s.key, market, horizon, min_lot, trim) if s else None
            return r.forecast["mean"].mean() if r is not None else None
        fob_vals = {"FOB min": fc_avg("fob_min"), "FOB avg": fc_avg("price"), "FOB max": fc_avg("fob_max")}
    fob_vals = {k_: v_ for k_, v_ in fob_vals.items() if v_ is not None and pd.notna(v_)}
    d0 = explore.CostInputs()
    cc = st.columns(6)
    ci = explore.CostInputs(
        freight_usd_t=cc[0].number_input("Freight (US$/t)", 0.0, 500.0, d0.freight_usd_t, 1.0, key="lc_fr"),
        insurance_pct=cc[1].number_input("Insurance (% of CFR)", 0.0, 5.0, d0.insurance_pct, 0.05, key="lc_ins"),
        duties_pct=cc[2].number_input("Duties & taxes (% of CIF)", 0.0, 100.0, d0.duties_pct, 0.5, key="lc_dut"),
        port_usd_t=cc[3].number_input("Port & handling (US$/t)", 0.0, 500.0, d0.port_usd_t, 1.0, key="lc_port"),
        inland_usd_t=cc[4].number_input("Inland transport (US$/t)", 0.0, 500.0, d0.inland_usd_t, 1.0, key="lc_inl"),
        usd_xof=cc[5].number_input("1 US$ in XOF", 300.0, 1000.0, d0.usd_xof, 1.0, key="lc_fx"),
    )
    fob_edit = st.data_editor(pd.DataFrame({"Basis": list(fob_vals), "FOB (US$/t)": [round(v_) for v_ in fob_vals.values()]}),
                              hide_index=True, disabled=["Basis"], key=f"lc_fob_{lc_v}_{basis}_{min_lot}_{trim}",
                              column_config={"FOB (US$/t)": NUM(format="%.0f", help="Type your own FOB quote to override.")})
    lc = pd.DataFrame({r_["Basis"]: explore.landed_cost(float(r_["FOB (US$/t)"]), ci) for _, r_ in fob_edit.iterrows()}).T
    st.dataframe(lc.round(1), width="stretch",
                 column_config={c_: NUM(format="%.1f") for c_ in lc.columns})


# ================================================================== DATA EXPLORER
with tab_x:
    st.caption("Build your own table from the India data. Everything follows the sidebar filters; download as CSV.")
    dims = {"Period": "bucket", "Variety": "variety", "Market": "importer", "Customs code": "hs_code"}
    c1, c2, c3 = st.columns(3)
    rows_by = c1.multiselect("Rows", list(dims), default=["Market"], key="x_rows")
    cols_by = c2.selectbox("Columns", ["(none)"] + list(dims), index=2, key="x_cols")
    measure = c3.selectbox("Measure", ["Tonnes", "Value (US$)", "FOB avg (US$/t)", "FOB min (US$/t)", "FOB max (US$/t)"], key="x_meas")
    mk_filter = st.multiselect("Only these markets (empty = all)", sorted(set(india_all["importer"]) - {"WORLD"}),
                               format_func=str.title, key="x_mk")
    d = india_all[(india_all["importer"] != "WORLD") & india_all["variety"].isin(varieties) &
                  (india_all["period"] >= start) & (india_all["period"] <= end)].copy()
    if mk_filter:
        d = d[d["importer"].isin(mk_filter)]
    d["bucket"] = explore.bucket(d["period"], freq)
    keys = [dims[r_] for r_ in rows_by] + ([dims[cols_by]] if cols_by != "(none)" else [])
    if not keys:
        st.info("Pick at least one row or column.")
    else:
        if measure in ("Tonnes", "Value (US$)", "FOB avg (US$/t)"):
            g = d.groupby(keys, as_index=False)[["qty_t", "value_usd"]].sum()
            g["val"] = g["qty_t"] if measure == "Tonnes" else g["value_usd"] if measure.startswith("Value") else g["value_usd"] / g["qty_t"]
        else:
            m_ = d.groupby(list(dict.fromkeys(keys + ["importer", "period"])), as_index=False)[["qty_t", "value_usd"]].sum()
            m_ = m_[(m_["qty_t"] >= min_lot) & (m_["value_usd"] > 0)]
            m_["p"] = m_["value_usd"] / m_["qty_t"]
            g = m_.groupby(keys, as_index=False)["p"].agg("min" if "min" in measure else "max").rename(columns={"p": "val"})
        if cols_by != "(none)" and rows_by:
            pv = g.pivot_table(index=[dims[r_] for r_ in rows_by], columns=dims[cols_by], values="val", aggfunc="sum")
            pv = pv.loc[pv.sum(axis=1).sort_values(ascending=False).index] if measure in ("Tonnes", "Value (US$)") else pv
            st.dataframe(pv.round(0), width="stretch")
            out = pv.reset_index()
        else:
            out = g[keys + ["val"]].rename(columns={"val": measure}).sort_values(measure, ascending=False)
            st.dataframe(out.round(0), hide_index=True, width="stretch")
        st.download_button("⬇ Download table (CSV)", out.to_csv(index=False), "rice_explorer.csv")


# ================================================================== SOURCES
with tab_src:
    st.markdown(f"""
**Scope.** Non-basmati rice only: parboiled, white/raw, broken, and paddy & brown. Basmati codes
({', '.join(EXCLUDED_CODES)}) are never downloaded or counted.

**India: Ministry of Commerce & Industry, Export Import Data Bank (monthly).**
`tradestat.commerce.gov.in` → MEIDB → *Commodity-wise all countries*. Every 8-digit rice code and destination,
volume (kg) and value (US$, FOB). Data usually appears 6–8 weeks after the month ends; the latest month is
provisional and re-downloaded until India revises it.

**FOB prices** are declared export value ÷ volume. *Avg* is volume-weighted. *Min* and *max* are the cheapest
and dearest destination that month, or the lowest and highest monthly price for one market over a quarter or year.
Shipments under the size set in the sidebar are left out, because India rounds values to US$10,000.

**Vietnam: UN Comtrade mirror data.** What importers declare buying from Vietnam (prices are mostly CIF).
Only milled vs broken can be separated. **Benin**: its own annual declarations to UN Comtrade.
**Benchmarks**: World Bank Pink Sheet (`{WORLD_BANK_CMO_URL.split('/')[-1]}`).

**Forecasts.** For each series four models are tried (seasonal ARIMA that knows India's ban and duty periods,
exponential smoothing, same month last year, recent 6-month average). Each is replayed over the last 12 months
and the most accurate is used. Ranges are 80% and 95% prediction intervals.
""")
    st.dataframe(pd.DataFrame(EVENTS, columns=["From", "To", "Event"]), hide_index=True, width="stretch")
    st.dataframe(pd.DataFrame([(k_, *v_) for k_, v_ in INDIA_CODES.items()],
                              columns=["Customs code", "Variety", "Description", "In use"]), hide_index=True, width="stretch")
    st.dataframe(fr, hide_index=True, width="stretch")
