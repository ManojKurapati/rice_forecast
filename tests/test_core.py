"""Unit tests for parsing, FOB ranges, landed cost and forecasting (no network)."""
import numpy as np
import pandas as pd

from rice_intel import explore, forecast, series
from rice_intel.sources import tradestat
from rice_intel.varieties import EXCLUDED_CODES, INDIA_CODES, INDIA_VARIETIES

PAGE = """<table><tr><th>S.No.</th><th>Country</th><th>Sep-2025 (R)</th><th>Sep-2026 (F)</th>
<th>%Growth</th></tr>
<tr><td>1</td><td>BENIN</td><td>122,824,405</td><td>142,002,400</td><td>16</td></tr>
<tr><td>2</td><td>COTE D&#039; IVOIRE</td><td>1,000</td><td>0</td><td>-</td></tr></table>"""


def test_tradestat_parse_and_rows():
    cols, data = tradestat.parse(PAGE)
    assert cols == [("2025-09", "R"), ("2026-09", "F")]
    assert data["BENIN"] == (122824405.0, 142002400.0)
    rows = tradestat.to_rows("10063019", "qty", cols, data)
    benin = [r for r in rows if r["importer"] == "BENIN" and r["period"] == "2026-09"][0]
    assert benin["qty_t"] == 142002.4 and benin["variety"].startswith("Parboiled")
    world = [r for r in rows if r["importer"] == "WORLD" and r["period"] == "2025-09"][0]
    assert world["qty_t"] == (122824405 + 1000) / 1000


def test_unpublished_month_skipped():
    cols = [("2025-11", "R"), ("2026-11", "A")]
    rows = tradestat.to_rows("10063019", "qty", cols, {"BENIN": (5.0, 0.0)})
    assert {r["period"] for r in rows} == {"2025-11"}


def test_basmati_excluded():
    assert not set(EXCLUDED_CODES) & set(INDIA_CODES)
    assert all("asmati" not in v or "non-basmati" in v for v in INDIA_VARIETIES)


def test_fob_range_min_max_and_trim():
    uv = pd.DataFrame({"period": ["2026-01"] * 5, "variety": ["P"] * 5,
                       "importer": list("ABCDE"), "qty_t": [1000] * 5,
                       "value_usd": [300e3, 350e3, 400e3, 450e3, 900e3]})
    uv["fob_usd_t"] = uv["value_usd"] / uv["qty_t"]
    r = series.fob_range(uv, ["period", "variety"]).iloc[0]
    assert (r.fob_min, r.fob_max, r.min_at, r.max_at) == (300, 900, "A", "E")
    assert r.fob_avg == 480
    t = series.fob_range(uv, ["period", "variety"], trim=0.1).iloc[0]
    assert 300 < t.fob_min < 350 and 450 < t.fob_max < 900


def test_bucket():
    p = pd.Series(["2026-01", "2026-05", "2026-12"])
    assert list(explore.bucket(p, "Q")) == ["2026-Q1", "2026-Q2", "2026-Q4"]
    assert list(explore.bucket(p, "Y")) == ["2026"] * 3


def test_landed_cost():
    c = explore.CostInputs(freight_usd_t=50, insurance_pct=1, port_usd_t=20, duties_pct=10,
                           inland_usd_t=5, usd_xof=600)
    r = explore.landed_cost(400, c)
    assert r["CIF"] == 450 * 1.01
    assert abs(r["Landed (US$/t)"] - (454.5 * 1.1 + 25)) < 1e-9
    assert abs(r["Landed (XOF/kg)"] - r["Landed (US$/t)"] * 0.6) < 1e-9


def test_forecast_recovers_seasonal_series():
    idx = pd.date_range("2019-01-01", periods=84, freq="MS")
    rng = np.random.default_rng(0)
    y = pd.Series(1000 + 300 * np.sin(np.arange(84) * 2 * np.pi / 12) + rng.normal(0, 30, 84), index=idx)
    r = forecast.forecast(y, horizon=6)
    assert r is not None and len(r.forecast) == 6
    assert (r.forecast["lo80"] <= r.forecast["mean"]).all() and (r.forecast["mean"] <= r.forecast["hi80"]).all()
    assert r.accuracy > 0.8
