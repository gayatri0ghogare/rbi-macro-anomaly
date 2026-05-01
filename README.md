# Macroeconomic Time-Series Anomaly Detection & Data Warehouse

An end-to-end data engineering and econometrics project that ingests real Indian
macroeconomic data, warehouses it in a star schema, transforms it with dbt, and
detects structural breaks and outliers using statistical methods.

Built as a demonstration of skills relevant to RBI DSIM's work in macroeconomic
data warehousing, time-series modelling, and indicator surveillance.

---

## Results Summary
> Anomaly scores represent magnitude of deviation (absolute value).
> Direction is preserved in the raw `value` column of `fact_macro_series`.

| Indicator | Method | Anomalies Found | Key Events Confirmed |
|---|---|---|---|
| CPI Combined | Chow Test | 4 structural breaks | Demonetization, COVID, 2022 inflation surge, 2023 rate pause |
| CPI Combined | PELT | 3 breakpoints | Regime shifts in inflation trajectory |
| CPI Combined | Z-score | 5 outliers | Extreme monthly readings |
| Forex Reserves | Chow Test | 4 structural breaks | All 4 macro shocks statistically significant (p≈0) |
| Forex Reserves | PELT | 5 breakpoints | Accumulation regime changes |
| USD/INR | Chow Test | 4 structural breaks | Currency regime shifts at each macro event |
| USD/INR | PELT | 7 breakpoints | Most breakpoints — daily series captures more transitions |
| USD/INR | Z-score | 4 outliers | Extreme depreciation/appreciation days |


**All Chow tests returned p≈0.000**, confirming that demonetization (Nov 2016),
COVID (Mar 2020), the 2022 inflation surge, and the 2023 RBI rate pause each
produced statistically significant structural breaks across CPI, forex reserves,
and the rupee exchange rate simultaneously.

---

## Architecture
```
RBI DBIE (Excel)          FRED API
CPI, Forex, Repo          USD/INR
│                      │
└──────────┬───────────┘
▼
PostgreSQL 18 — Star Schema
┌─────────────────────────┐
│  fact_macro_series      │
│  dim_indicator          │
│  dim_time (Indian FY)   │
│  dim_source             │
│  dim_geography          │
│  anomaly_results        │
└─────────────────────────┘
│
▼
dbt models
┌─────────────────────────┐
│  stg_cpi (YoY, MoM)    │
│  stg_forex (WoW, 4w MA)│
│  mart_macro_monthly     │
│  (real interest rate)   │
└─────────────────────────┘
│
▼
Anomaly Detection
┌─────────────────────────┐
│  Z-score (rolling 12m) │
│  PELT (ruptures, RBF)  │
│  Chow test (known dates)│
└─────────────────────────┘
│
▼
matplotlib visualizations saved to anomaly/plots/
```
---

## Dataset

| Indicator | Source | Frequency | Coverage | Rows |
|---|---|---|---|---|
| CPI Rural/Urban/Combined | RBI DBIE | Monthly | Jan 2013 – Dec 2025 | 468 |
| Forex Reserves (USD bn) | RBI DBIE | Weekly | Apr 2001 – Apr 2026 | 1,310 |
| Repo Rate | RBI DBIE LAF | Monthly | Oct 2013 – Jun 2023 | 87 |
| USD/INR Exchange Rate | FRED (DEXINUS) | Daily | Jan 2015 – Apr 2026 | 2,827 |

All data is real — sourced directly from RBI DBIE and the St. Louis Fed.
No synthetic or toy datasets are used.

---

## Anomaly Detection Methodology

### Z-score (Rolling)
Applied a 12-period rolling window Z-score rather than a global Z-score.
Global Z-score on CPI underestimates outliers in the 2022 high-inflation
period because the long-run mean suppresses the score. Rolling Z-score is
locally sensitive to regime.

Threshold: 2.5σ for CPI (tighter — monthly series, less noise),
3.0σ for forex and USD/INR (daily/weekly series, more noise).

### PELT (Pruned Exact Linear Time)
Used the `ruptures` library with RBF cost function, which detects shifts
in both mean and variance. Penalty parameter tuned per series:
- CPI: 8.0 (sensitive — monthly series, fewer observations)
- Forex: 15.0 (moderate — weekly series)
- USD/INR: 20.0 (conservative — daily series, avoid false positives)

PELT finds breakpoints without requiring prior knowledge of event dates.

### Chow Test
Tested structural break significance at four known macro event dates.
The Chow test fits linear regressions on each sub-period and tests
whether the coefficients differ significantly (F-test, α=0.05).

This confirms whether events that appear visually significant are
statistically significant — important distinction for policy analysis.

### Real Interest Rate
Computed in `mart_macro_monthly` as:
real_interest_rate = repo_rate - CPI_yoy_inflation
Negative real rates (repo rate below inflation) indicate accommodative
monetary policy. The COVID period shows sustained negative real rates
as RBI prioritised growth over inflation targeting.

---

## Repository Structure

```
rbi-macro-anomaly/
├── ingestion/
│   ├── db.py                  # SQLAlchemy engine, dim_time upsert
│   ├── fred_ingest.py         # FRED API → USD/INR
│   ├── rbi_ingest.py          # RBI DBIE Excel → CPI, Forex, Repo
│   └── data/                  # Raw Excel files (gitignored)
├── warehouse/
│   └── init.sql               # Star schema DDL + seed data
├── dbt_models/
│   ├── models/staging/
│   │   ├── stg_cpi.sql        # YoY, MoM inflation rates
│   │   └── stg_forex.sql      # WoW change, rolling average
│   └── models/marts/
│       └── mart_macro_monthly.sql  # Wide monthly table, real rate
├── anomaly/
│   ├── detect.py              # Z-score, PELT, Chow test
│   ├── visualize.py           # Matplotlib plots
│   └── plots/                 # Output PNGs (embedded below)
├── tests/
│   ├── conftest.py
│   ├── test_ingestion.py
│   └── test_anomaly.py
├── dashboard/
│   └── README.md              # Visualisation notes
├── docker-compose.yml         # Postgres only (production deploy)
├── requirements.txt
└── README.md
```

## Visualizations

### CPI Combined — Anomaly Detection
![CPI Anomalies](anomaly/plots/cpi_anomalies.png)

### India Forex Reserves — Structural Breaks
![Forex Anomalies](anomaly/plots/forex_anomalies.png)

### USD/INR Exchange Rate — Outliers & Breaks
![USD/INR Anomalies](anomaly/plots/usdinr_anomalies.png)

---

## How to Run

### Prerequisites
- Python 3.11+
- PostgreSQL 15+
- dbt-postgres

### Setup

```bash
# 1. Create virtual environment
python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # Mac/Linux

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set up environment variables
cp .env.example .env
# Edit .env with your Postgres credentials and FRED API key

# 4. Create database
psql -U postgres -c "CREATE USER rbi_user WITH PASSWORD 'rbi_secure_pass';"
psql -U postgres -c "CREATE DATABASE rbi_macro OWNER rbi_user;"

# 5. Load schema
psql -U rbi_user -d rbi_macro -f warehouse/init.sql

# 6. Run ingestion
cd ingestion
python fred_ingest.py
python rbi_ingest.py

# 7. Run dbt transformations
cd ../dbt_models
dbt run

# 8. Run anomaly detection
cd ../anomaly
python detect.py
python visualize.py
```

---

## Key Design Decisions

**Why star schema over a flat table?**
Star schema separates facts (values) from dimensions (metadata), making
time-series queries fast and the model extensible. Adding a new indicator
requires only a new row in `dim_indicator` — no schema migration.

**Why Indian fiscal year in `dim_time`?**
RBI reports and budgets use April–March fiscal years. Storing `fiscal_year`
and `fiscal_quarter` natively avoids recalculating them in every query.

**Why dbt for transformations?**
dbt enforces the raw → staging → mart separation. Raw data is never
modified. Transformations are version-controlled SQL. This mirrors how
production data warehouses at institutions like RBI operate.

**Why rolling Z-score over global?**
Macro time series are non-stationary — their mean and variance change
over time. A global Z-score computed over a 10-year window would miss
outliers in sub-periods with different statistical properties.

**Why both PELT and Chow test?**
PELT is data-driven — it finds breaks without prior knowledge.
Chow test is hypothesis-driven — it confirms whether known events
(demonetization, COVID) produced statistically significant regime changes.
Using both provides discovery + confirmation, which is more rigorous
than either alone.

---

## What I Learned

- Designing a star schema for time-series macro data and the tradeoffs
  vs. wide flat tables
- Indian fiscal year conventions and how they affect time dimension design
- dbt model materialisation strategy (views for staging, tables for marts)
- Difference between point anomalies (Z-score) and structural breaks
  (PELT, Chow) and when each is appropriate
- Idempotent ingestion patterns using `ON CONFLICT DO NOTHING`
- Parsing real-world RBI Excel files with inconsistent headers

---

## References

- RBI DBIE: https://dbie.rbi.org.in
- FRED (DEXINUS): https://fred.stlouisfed.org/series/DEXINUS
- Killick R., Fearnhead P., Eckley I.A. (2012) — Optimal detection of
  changepoints with a linear computational cost. JASA.
- Chow, G.C. (1960) — Tests of equality between sets of coefficients
  in two linear regressions. Econometrica.