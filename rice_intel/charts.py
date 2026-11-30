"""Plotly charts. Every chart carries `customdata` so a click can drive a drill-down."""
import pandas as pd
import plotly.graph_objects as go

from .varieties import BROKEN, MILLED_ALL, PADDY_BROWN, PARBOILED, WHITE

# Fixed order (colour-blind-safe palette): colour follows the variety, never its rank.
COLORS = {PARBOILED: "#257de0", WHITE: "#f47230", BROKEN: "#00b894", PADDY_BROWN: "#f2a600",
          MILLED_ALL: "#6a4ce2"}
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
HIGHLIGHT, MUTED = "#f47230", "#8a94a6"
GRID = "rgba(128,128,128,0.18)"


def rgba(hex_color: str, a: float) -> str:
    h = hex_color.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{a})"


def layout(fig, title, ytitle=None, height=380, hover="x unified"):
    fig.update_layout(
        title=dict(text=title, x=0, font=dict(size=15)), height=height,
        margin=dict(l=10, r=10, t=50, b=10), hovermode=hover, clickmode="event+select",
        legend=dict(orientation="h", y=-0.18, x=0), plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)", yaxis_title=ytitle, dragmode=False)
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor=GRID, zeroline=False)
    return fig


def stacked_volumes(df: pd.DataFrame, title: str, ytitle: str = "tonnes"):
    """df: bucket, variety, qty_t. Click a segment -> (bucket, variety)."""
    fig = go.Figure()
    for v, color in COLORS.items():
        d = df[df["variety"] == v]
        if d.empty or d["qty_t"].fillna(0).sum() == 0:
            continue
        fig.add_bar(x=d["bucket"], y=d["qty_t"], name=v, marker_color=color,
                    marker_line_color="rgba(255,255,255,0.9)", marker_line_width=1,
                    customdata=list(zip(d["bucket"], [v] * len(d))),
                    hovertemplate="%{y:,.0f} t<extra>" + v + "</extra>")
    fig.update_layout(barmode="stack", bargap=0.15)
    fig = layout(fig, title, ytitle)
    fig.update_xaxes(type="category")
    fig.update_yaxes(rangemode="tozero")
    return fig


def fob_bands(fr: pd.DataFrame, title: str, show_band=True):
    """fr: bucket, variety, fob_avg, fob_min, fob_max, min_at, max_at, n.
    Line = weighted average, shaded band = min..max. Click a point -> (bucket, variety)."""
    fig = go.Figure()
    for v, color in COLORS.items():
        d = fr[fr["variety"] == v]
        if d.empty:
            continue
        if show_band:
            fig.add_scatter(x=list(d["bucket"]) + list(d["bucket"][::-1]),
                            y=list(d["fob_max"]) + list(d["fob_min"][::-1]), fill="toself",
                            fillcolor=rgba(color, 0.14), line=dict(width=0), mode="lines",
                            hoverinfo="skip", showlegend=False, legendgroup=v)
            for col, dash, lab, at in [("fob_max", "dot", "max", "max_at"), ("fob_min", "dot", "min", "min_at")]:
                fig.add_scatter(x=d["bucket"], y=d[col], mode="lines", line=dict(color=color, width=1, dash=dash),
                                name=f"{v} {lab}", legendgroup=v, showlegend=False,
                                customdata=list(zip(d["bucket"], [v] * len(d), d[at].astype(str))),
                                hovertemplate=f"{lab} %{{y:,.0f}} (%{{customdata[2]}})<extra>{v}</extra>")
        fig.add_scatter(x=d["bucket"], y=d["fob_avg"], mode="lines+markers", name=v, legendgroup=v,
                        line=dict(color=color, width=2), marker=dict(size=7),
                        customdata=list(zip(d["bucket"], [v] * len(d), d["n"])),
                        hovertemplate="avg %{y:,.0f} US$/t · %{customdata[2]} prices<extra>" + v + "</extra>")
    fig = layout(fig, title, "US$ per tonne (FOB)")
    fig.update_xaxes(type="category")
    return fig


def lines(df: pd.DataFrame, x: str, y: str, group: str, title: str, ytitle: str, colors=None):
    fig = go.Figure()
    for i, (k, d) in enumerate(df.groupby(group, sort=False)):
        c = (colors or {}).get(k, SERIES[i % len(SERIES)])
        fig.add_scatter(x=d[x], y=d[y], mode="lines+markers", name=str(k), line=dict(color=c, width=2),
                        marker=dict(size=6), customdata=list(zip(d[x], [k] * len(d))),
                        hovertemplate="%{y:,.0f}<extra>" + str(k) + "</extra>")
    fig = layout(fig, title, ytitle)
    fig.update_xaxes(type="category")
    return fig


def ranking(df: pd.DataFrame, label: str, value: str, title: str, highlight=frozenset(),
            n=15, fmt=",.0f", unit=""):
    """Horizontal bars. Click a bar -> its label."""
    d = df.head(n).iloc[::-1]
    colors = [HIGHLIGHT if x in highlight else SERIES[0] for x in d[label]]
    fig = go.Figure(go.Bar(x=d[value], y=d[label], orientation="h", marker_color=colors,
                           customdata=d[label], text=[f"{v:{fmt}}{unit}" for v in d[value]],
                           textposition="outside", cliponaxis=False,
                           hovertemplate="%{y}: %{x:" + fmt + "}" + unit + "<extra></extra>"))
    fig = layout(fig, title, None, height=max(300, 26 * len(d) + 90), hover="closest")
    fig.update_layout(showlegend=False, margin=dict(l=10, r=60, t=50, b=10))
    fig.update_xaxes(gridcolor=GRID, showgrid=True)
    fig.update_yaxes(showgrid=False, type="category")
    return fig


def price_dots(d: pd.DataFrame, title: str, highlight=frozenset()):
    """Every market's FOB in one month/variety, sized by tonnes. Click -> market."""
    d = d.sort_values("fob_usd_t")
    colors = [HIGHLIGHT if m in highlight else SERIES[0] for m in d["importer"]]
    fig = go.Figure(go.Bar(x=d["fob_usd_t"], y=d["importer"], orientation="h", marker_color=colors,
                           customdata=list(zip(d["importer"], d["qty_t"])),
                           text=[f"${v:,.0f}" for v in d["fob_usd_t"]], textposition="outside", cliponaxis=False,
                           hovertemplate="%{y}: US$%{x:,.0f}/t · %{customdata[1]:,.0f} t<extra></extra>"))
    fig = layout(fig, title, None, height=max(280, 22 * len(d) + 90), hover="closest")
    fig.update_layout(showlegend=False, margin=dict(l=10, r=70, t=50, b=10))
    fig.update_xaxes(gridcolor=GRID, showgrid=True, title="US$ per tonne (FOB)")
    fig.update_yaxes(type="category")
    return fig


def forecast_chart(hist: pd.Series, fc: pd.DataFrame, title: str, ytitle: str,
                   scenario: pd.Series | None = None, scenario_label="Your scenario",
                   restriction: pd.DataFrame | None = None, history_months=48):
    h = hist.iloc[-history_months:]
    fig = go.Figure()
    xb = list(fc.index) + list(fc.index[::-1])
    fig.add_scatter(x=xb, y=list(fc["hi95"]) + list(fc["lo95"][::-1]), fill="toself", mode="lines",
                    fillcolor=rgba(SERIES[0], 0.12), line=dict(width=0), name="95% range", hoverinfo="skip")
    fig.add_scatter(x=xb, y=list(fc["hi80"]) + list(fc["lo80"][::-1]), fill="toself", mode="lines",
                    fillcolor=rgba(SERIES[0], 0.25), line=dict(width=0), name="80% range", hoverinfo="skip")
    fig.add_scatter(x=h.index, y=h.values, name="Actual", mode="lines", line=dict(color=MUTED, width=2),
                    hovertemplate="%{y:,.0f}<extra>Actual</extra>")
    fig.add_scatter(x=[h.index[-1]] + list(fc.index), y=[h.iloc[-1]] + list(fc["mean"]), name="Model forecast",
                    mode="lines+markers", line=dict(color=SERIES[0], width=2), marker=dict(size=8),
                    hovertemplate="%{y:,.0f}<extra>Model forecast</extra>")
    if restriction is not None:
        fig.add_scatter(x=[h.index[-1]] + list(restriction.index), y=[h.iloc[-1]] + list(restriction["mean"]),
                        mode="lines", name="If India restricts exports again",
                        line=dict(color=SERIES[7], width=2, dash="dash"),
                        hovertemplate="%{y:,.0f}<extra>Restriction scenario</extra>")
    if scenario is not None:
        fig.add_scatter(x=[h.index[-1]] + list(scenario.index), y=[h.iloc[-1]] + list(scenario.values),
                        mode="lines+markers", name=scenario_label, line=dict(color=HIGHLIGHT, width=3),
                        marker=dict(size=9, symbol="diamond"),
                        hovertemplate="%{y:,.0f}<extra>" + scenario_label + "</extra>")
    fig = layout(fig, title, ytitle, height=430)
    if ytitle.startswith("tonnes"):
        fig.update_yaxes(rangemode="tozero")
    return fig
