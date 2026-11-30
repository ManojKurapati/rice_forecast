"""Forecasting with automatic model choice by backtest.

For each series we try several models, replay the last 12 months as if we were
forecasting live (rolling origin), and keep the model with the lowest error.
Volumes are modelled in log space (multiplicative seasonality, no negative forecasts).

Indian export restrictions (bans/duties) enter the ARIMA model as a 0/1 input, so a ban
period is not mistaken for a collapse in demand, and we can run a
"what if restrictions come back" scenario.
"""
import warnings
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

from statsmodels.tsa.exponential_smoothing.ets import ETSModel  # noqa: E402
from statsmodels.tsa.statespace.sarimax import SARIMAX  # noqa: E402

Z80, Z95 = 1.2816, 1.96


@dataclass
class Result:
    history: pd.Series
    forecast: pd.DataFrame            # index=date; mean, lo80, hi80, lo95, hi95
    model: str
    scores: dict                       # model -> WAPE over backtest
    backtest: pd.DataFrame             # origin, date, horizon, actual, predicted
    scenario: pd.DataFrame | None = None
    notes: list = field(default_factory=list)

    @property
    def accuracy(self):
        s = self.scores.get(self.model)
        return None if s is None or np.isnan(s) else 1 - s


# ---------------------------------------------------------------- models
class Transform:
    """Volumes: log(y + c) with c = 10% of a typical month, so an occasional zero month
    (no vessel sailed) isn't treated as an extreme outlier. Prices: plain log."""

    def __init__(self, y, kind):
        self.kind = kind
        pos = y[y > 0]
        self.c = max(1.0, 0.1 * float(pos.median())) if kind == "volume" and len(pos) else 0.0

    def fwd(self, y):
        return np.log(y + self.c)

    def inv(self, z):
        z = np.asarray(z, dtype=float)
        return np.maximum(np.exp(z) - self.c, 0) if self.kind == "volume" else np.exp(z)


def _sarima(z, h, x=None, xf=None, seasonal=True):
    if x is not None and (np.ptp(x.values) == 0):
        x, xf = None, None
    order = (0, 1, 1) if seasonal else (1, 1, 0)
    sorder = (0, 1, 1, 12) if seasonal else (0, 0, 0, 0)
    m = SARIMAX(z, exog=x, order=order, seasonal_order=sorder,
                enforce_stationarity=False, enforce_invertibility=False).fit(disp=False)
    f = m.get_forecast(h, exog=xf)
    return f.predicted_mean.values, np.sqrt(f.var_pred_mean.values)


def _ets(z, h, x=None, xf=None, seasonal=True):
    m = ETSModel(z, error="add", trend="add", damped_trend=True,
                 seasonal="add" if seasonal else None, seasonal_periods=12 if seasonal else None
                 ).fit(disp=False, maxiter=200)
    p = m.get_prediction(start=len(z), end=len(z) + h - 1).summary_frame(alpha=0.05)
    sd = (p["pi_upper"] - p["pi_lower"]).values / (2 * Z95)
    return p["mean"].values, sd


def _snaive(z, h, x=None, xf=None, seasonal=True):
    lag = 12 if seasonal and len(z) >= 12 else 1
    vals = np.array([z.iloc[len(z) - lag + (i % lag)] for i in range(h)])
    resid = (z - z.shift(lag)).dropna()
    sd = np.full(h, resid.std() if len(resid) > 2 else 0.5) * np.sqrt(1 + np.arange(h) // lag)
    return vals, sd


def _recent(z, h, x=None, xf=None, seasonal=True):
    """Average of the last 6 months, flat."""
    w = z.iloc[-6:]
    sd = np.full(h, (z - z.rolling(6).mean().shift(1)).dropna().std())
    return np.full(h, w.mean()), sd


MODELS = {"Seasonal ARIMA": _sarima, "Exponential smoothing": _ets,
          "Same month last year": _snaive, "Recent 6-month average": _recent}
PRICE_MODELS = {"ARIMA": _sarima, "Exponential smoothing": _ets, "Last price": _snaive}


# ---------------------------------------------------------------- driver
def forecast(*args, **kw):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return _forecast(*args, **kw)


def _forecast(y: pd.Series, horizon: int = 6, kind: str = "volume",
             restriction: pd.Series | None = None, backtest_months: int = 12,
             scenario_from: pd.Timestamp | None = None) -> Result | None:
    y = y.dropna().astype(float).asfreq("MS")
    y = y.interpolate(limit=2).dropna() if kind == "price" else y.fillna(0)
    if kind == "price":
        y = y[y > 0]
    notes = []
    if len(y) < 24:
        return None
    seasonal = kind == "volume" and len(y) >= 36
    models = MODELS if kind == "volume" else PRICE_MODELS
    if not seasonal and kind == "volume":
        notes.append("Less than 3 years of history: seasonal pattern not modelled.")

    tf = Transform(y, kind)
    z = tf.fwd(y)
    fut = pd.date_range(y.index[-1] + pd.offsets.MonthBegin(), periods=horizon, freq="MS")
    x = xf = None
    if restriction is not None:
        x = restriction.reindex(y.index).fillna(0).to_frame("restricted")
        xf = pd.DataFrame({"restricted": np.zeros(horizon)}, index=fut)

    # rolling-origin backtest
    rows = []
    n = len(y)
    origins = range(max(24, n - backtest_months), n)
    for name, fn in models.items():
        for o in origins:
            hh = min(horizon, n - o)
            try:
                xo = x.iloc[:o] if x is not None else None
                xfo = x.iloc[o:o + hh] if x is not None else None
                mu, _ = fn(z.iloc[:o], hh, xo, xfo, seasonal)
            except Exception:
                continue
            for k in range(hh):
                rows.append((name, y.index[o - 1], y.index[o + k], k + 1,
                             y.iloc[o + k], float(tf.inv(np.array([mu[k]]))[0])))
    bt = pd.DataFrame(rows, columns=["model", "origin", "date", "horizon", "actual", "predicted"])
    scores = {}
    for name in models:
        b = bt[bt["model"] == name]
        scores[name] = (b["actual"] - b["predicted"]).abs().sum() / b["actual"].abs().sum() \
            if len(b) and b["actual"].abs().sum() > 0 else np.nan
    ranked = sorted((s, m) for m, s in scores.items() if not np.isnan(s))
    best = ranked[0][1] if ranked else list(models)[-1]

    mu = sd = None
    for _, name in ranked or [(0, best)]:
        try:
            mu, sd = models[name](z, horizon, x, xf, seasonal)
            if np.all(np.isfinite(mu)):
                best = name
                break
        except Exception:
            continue
    if mu is None:
        return None
    sd = np.nan_to_num(sd, nan=np.nanmax(sd) if np.isfinite(sd).any() else 0.5)
    fc = pd.DataFrame({
        "sd": sd,
        "mean": tf.inv(mu),
        "lo80": tf.inv(mu - Z80 * sd),
        "hi80": tf.inv(mu + Z80 * sd),
        "lo95": tf.inv(mu - Z95 * sd),
        "hi95": tf.inv(mu + Z95 * sd),
    }, index=fut)

    scenario = None
    if x is not None and np.ptp(x.values) > 0 and kind == "volume":
        start = scenario_from or fut[0]
        xs = pd.DataFrame({"restricted": (fut >= start).astype(float)}, index=fut)
        try:
            smu, _ = _sarima(z, horizon, x, xs, seasonal)
            base, _ = _sarima(z, horizon, x, xf, seasonal)
            # apply the modelled restriction effect to the chosen baseline
            ratio = tf.inv(smu) / np.maximum(tf.inv(base), 1e-9)
            scenario = pd.DataFrame({"mean": fc["mean"].values * ratio}, index=fut)
        except Exception:
            pass

    if kind == "volume" and (y.iloc[-12:] == 0).sum() >= 6:
        notes.append("Shipments were zero in many recent months; treat this forecast with care.")
    return Result(y, fc, best, scores, bt[bt["model"] == best].reset_index(drop=True),
                  scenario, notes)
