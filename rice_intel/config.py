"""Settings. Override any of these with environment variables of the same name."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("RICE_DATA_DIR", "").strip() or ROOT / "data")
DB_PATH = DATA_DIR / "rice.sqlite"

# First calendar year of history to download.
START_YEAR = int(os.environ.get("RICE_START_YEAR", "").strip() or 2019)

# Free UN Comtrade key (comtradeplus.un.org -> "comtrade - v1" subscription).
# Optional: without it the public preview API is used (slower, 500 rows/call).
COMTRADE_API_KEY = os.environ.get("COMTRADE_API_KEY", "").strip()

# World Bank "Pink Sheet" monthly file. The World Bank changes this link
# every month: copy the current "Monthly prices" XLSX link from
# https://www.worldbank.org/en/research/commodity-markets
WORLD_BANK_CMO_URL = os.environ.get("WORLD_BANK_CMO_URL", "").strip() or (
    "https://thedocs.worldbank.org/en/doc/18675f1d1639c7a34d463f59263ba0a2-0050012025/"
    "related/CMO-Historical-Data-Monthly.xlsx"
)

# Markets the dashboard highlights (TradeStat country names, upper case).
FOCUS_MARKETS = ["BENIN", "TOGO", "NIGERIA", "NIGER", "COTE D' IVOIRE", "GHANA",
                 "GUINEA", "SENEGAL", "CAMEROON"]
HOME_MARKET = "BENIN"

# Be polite to government servers.
TRADESTAT_WORKERS = int(os.environ.get("TRADESTAT_WORKERS", "").strip() or 3)
HTTP_TIMEOUT = 90

CA_BUNDLE = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("SSL_CERT_FILE") or True
