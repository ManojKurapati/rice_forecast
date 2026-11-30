"""World Bank Pink Sheet benchmark export prices (US$/t, monthly)."""
import io

import pandas as pd
import requests

from .. import store
from ..config import CA_BUNDLE, HTTP_TIMEOUT, WORLD_BANK_CMO_URL

WANT = {"Rice, Thai 5%": "Thai 5% broken (FOB Bangkok)",
        "Rice, Thai 25%": "Thai 25% broken (FOB Bangkok)",
        "Rice, Thai A.1": "Thai A1 super broken (FOB Bangkok)",
        "Rice, Viet Namese 5%": "Vietnam 5% broken (FOB)"}


def update(progress=print):
    r = requests.get(WORLD_BANK_CMO_URL, timeout=HTTP_TIMEOUT, verify=CA_BUNDLE)
    r.raise_for_status()
    raw = pd.read_excel(io.BytesIO(r.content), sheet_name="Monthly Prices", header=None)
    hdr_row = next(i for i in range(10) if raw.iloc[i].astype(str).str.contains("Rice").any())
    hdr = [str(h).strip() for h in raw.iloc[hdr_row]]
    out = []
    for col, label in WANT.items():
        if col not in hdr:
            continue
        s = raw.iloc[hdr_row + 2:, [0, hdr.index(col)]].dropna()
        s.columns = ["m", "usd_t"]
        s = s[s["m"].astype(str).str.match(r"^\d{4}M\d{2}$")]
        s["period"] = s["m"].str.replace("M", "-")
        s["usd_t"] = pd.to_numeric(s["usd_t"], errors="coerce")
        s["series"] = label
        out.append(s.dropna())
    df = pd.concat(out)
    store.upsert_prices(df)
    progress(f"World Bank prices: {len(df)} rows, latest {df['period'].max()}")
    return df["period"].max()
