# Rice Import Watch

Interactive dashboard and forecasts of **non-basmati rice exports from India and Vietnam**, built
from official government trade data, for a team running rice mills in **Benin**. It shows how much
rice is heading to Benin and its neighbours, by variety, at what **FOB price (average, minimum and
maximum)**, and what to expect over the coming months.

Basmati is out of scope: its customs codes are never downloaded or counted.

## What the dashboard does

Everything follows the sidebar: focus market, varieties, period, grouping (month / quarter / year),
and the FOB price rules. Every chart is clickable.

| Tab | What you can do |
|---|---|
| **Overview** | Year-to-date volumes and change, this month's FOB min / avg / max for each variety with the cheapest and dearest market, and the forecast outlook table with Excel download. |
| **Volumes** | Stacked volumes by variety for any destination. **Click a segment** to see which markets took it, with tonnes, share and FOB avg/min/max (or the 8-digit customs codes for a single market). **Click a market** in the ranking to open its own volume and FOB history. |
| **FOB prices** | Average FOB line with a shaded **min–max band** per variety. **Click a point** to see every market's price that month, cheapest to dearest. Compare markets side by side, with their own min/avg/max. Optional World Bank benchmarks. |
| **Focus market** | Monthly shipments (click for customs-code detail), FOB to that market with min/max per quarter or year, Benin's own import records by supplier, and a neighbouring-markets table over a window you choose. |
| **Vietnam** | Volumes as recorded by importers (click to see buyers), declared prices with min–max band, biggest buyers by year, and an editable table for hand-entered variety data (Jasmine, ST25, …). |
| **Forecasts & scenarios** | Forecast any volume, FOB average, **FOB min** or **FOB max** series. **Change the numbers**: adjust the whole forecast by a percentage, type over any month, or switch on the "India restricts exports again" scenario. Download your scenario. **Landed cost calculator**: FOB min / avg / max (actual or forecast, or your own quote) plus your freight, insurance, duties, port and inland costs, in US$/t and XOF/kg. |
| **Data explorer** | Build any pivot table (rows × columns × tonnes / value / FOB avg / min / max) and download it as CSV. |
| **Sources** | Where every number comes from, the customs codes, key policy events and data freshness. |

### How FOB min and max are worked out

India publishes each shipment's declared **FOB value** and volume. Price = value ÷ tonnes.

- **Across markets**: for each month and variety, every destination that took at least the
  minimum lot (500 t by default) has a price. *Min* and *max* are the cheapest and dearest of those,
  and the dashboard names the market. *Avg* is volume-weighted.
- **For one market**: it has one price per variety per month, so with quarter or year grouping
  *min* and *max* are its lowest and highest monthly price in that period.
- **Outliers**: switch the range to the 10th–90th percentile in the sidebar to ignore odd lots
  (for example small retail packs to Europe).
- **Small lots are left out**: India rounds values to US$10,000, which distorts the price of small
  shipments. The threshold is adjustable.
- **Vietnam prices are mostly CIF**: they are declared by the importers, so they include freight
  to the buyer.

## Deploy

The repository is ready to deploy as is. It includes the data (`data/rice.sqlite`, India and
Vietnam history from January 2019 to September 2026), so the app works on first launch.

### Option A: Streamlit Community Cloud (free, simplest)

1. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub, click **Create app**.
2. Repository `ManojKurapati/rice_forecast`, branch `main`, main file `app.py`.
3. Under **Advanced settings**, pick Python **3.12**. Optionally add secrets (see *Settings* below).
4. Deploy. The first page load runs all the forecasts (about 30 seconds); after that they're cached
   for an hour.

You can restrict who can view the app in its sharing settings, for example to your team's emails.

### Option B: Docker (any server or cloud)

```bash
docker build -t rice-import-watch .
```

```bash
docker run -p 8501:8501 rice-import-watch
```

Open http://localhost:8501. To keep downloaded data between restarts, mount a volume on
`/app/data`. Behind a reverse proxy the health check is at `/_stcore/health`.

### Option C: On a laptop

Python 3.11–3.13. Double-click `start_dashboard.bat` (Windows) or run `./start_dashboard.sh`
(Mac/Linux). Or:

```bash
pip install -r requirements.txt
```

```bash
streamlit run app.py
```

## Keeping the data fresh

- **Automatically (GitHub)**: `.github/workflows/refresh-data.yml` runs every Monday. It downloads
  new months and commits `data/rice.sqlite`, which also redeploys a Streamlit Cloud app. Run it by
  hand from the **Actions** tab ("Refresh data" → *Run workflow*). It needs Actions enabled with
  read/write permission (Settings → Actions → General → Workflow permissions).
- **From the app**: click **Download latest data** in the sidebar. On Streamlit Cloud that change
  lasts only until the app restarts, so use the GitHub workflow there.
- **From the command line**:

```bash
python -m rice_intel update
```

India publishes about 6–8 weeks after each month ends, and the latest month is provisional until
India revises it. The tool re-downloads the last four months on every update.

## Settings

Set these as environment variables, as Streamlit Cloud secrets, or as GitHub Actions
secrets/variables for the refresh workflow.

| Name | Default | Purpose |
|---|---|---|
| `COMTRADE_API_KEY` | none | Free key from comtradeplus.un.org ("comtrade - v1"). Lifts UN Comtrade's daily limit for Vietnam data. Add it as a GitHub **secret**. |
| `WORLD_BANK_CMO_URL` | Jan 2025 link | Current "Monthly prices" XLSX link from worldbank.org/en/research/commodity-markets (it changes monthly). GitHub **variable**. |
| `RICE_START_YEAR` | 2019 | First year of history to download. |
| `RICE_DATA_DIR` | `./data` | Where the database lives. |

Focus markets (Benin, Togo, Nigeria, Niger, Côte d'Ivoire, Ghana, Guinea, Senegal, Cameroon) are
listed in `rice_intel/config.py`.

## Data sources

| Source | Gives | Detail |
|---|---|---|
| India, Ministry of Commerce, **TradeStat** (tradestat.commerce.gov.in) | Monthly exports by 8-digit code × destination: tonnes and US$ FOB | Parboiled, white/raw, broken, paddy & brown. India's 2025 code change is mapped so series run continuously. |
| **UN Comtrade**, imports from Vietnam reported by each importer | Vietnam's exports by destination × month | Milled vs broken only. Vietnam's own portals block automated access from abroad, and Vietnam stopped reporting to Comtrade after 2023. |
| **UN Comtrade**, Benin's own declarations | Benin's annual imports by supplier | Latest year 2024. |
| **World Bank Pink Sheet** | Thai 5%, Thai 25%, Thai A1, Vietnam 5% benchmarks | Monthly. |

## Forecasts

For each series the tool tries four models:
- seasonal ARIMA, which knows India's 2022–24 bans and duties
- exponential smoothing
- same month last year
- recent 6-month average

It replays each over the last 12 months and keeps the most accurate. The accuracy score and the
80%/95% ranges are shown with every forecast.

Shipments to a single country arrive by the shipload, so 3- and 6-month totals are more reliable
than single months. The forecasts are statistical: they don't know about new policy
announcements, harvests or freight shocks. Use the scenario tools for those.

## Code layout

```
app.py                     dashboard (Streamlit)
rice_intel/
  sources/tradestat.py     India fetcher (TradeStat monthly, every code x destination)
  sources/comtrade.py      Vietnam mirror data, Benin annual imports
  sources/worldbank.py     benchmark prices
  varieties.py             customs codes -> variety groups (basmati excluded)
  series.py                clean monthly series, FOB min/avg/max
  explore.py               drill-downs, period grouping, landed cost
  forecast.py              model selection by backtest
  outlook.py               the standard forecast set and Excel export
  store.py                 SQLite cache
tests/                     unit tests and a headless test of the whole dashboard
```

Run the tests:

```bash
pip install -r requirements-dev.txt
```

```bash
python -m pytest -q tests
```
