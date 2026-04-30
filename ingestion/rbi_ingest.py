"""
RBI DBIE Ingestion Script
Parses three Excel files downloaded from DBIE and loads into fact_macro_series.

Datasets:
  - CPI (Rural, Urban, Combined) — monthly, base 2024=100, ~15 months
  - Forex Reserves (Total, USD millions) — weekly, back to 2001
  - Repo Rate (derived from LAF auction cut-off rates) — resampled to monthly
"""

import datetime
import pandas as pd
from pathlib import Path
from sqlalchemy import text
from loguru import logger

from db import get_engine, get_dim_ids, upsert_time_dim

DATA_DIR = Path(__file__).parent / "data"


# ------------------------------------------------------------------ #
#  PARSER 1 — CPI                                                      #
# ------------------------------------------------------------------ #

def parse_cpi(filepath: Path) -> pd.DataFrame:
    """
    Uses sheet 0: CPI 2012=100 (All India) — 156 months from Jan 2013.
    """
    logger.info(f"Parsing CPI from {filepath.name} — using 2012=100 sheet")
    wb_data = pd.read_excel(filepath, sheet_name=0, header=None)

    records = []
    for _, row in wb_data.iterrows():
        # We only want the General Index row (not sub-categories)
        if row[2] != "A) General Index":
            continue

        month_str = row[1]  # e.g. 'MAR-2026'
        if not isinstance(month_str, str):
            continue

        try:
            # Parse 'MAR-2026' → last day of that month
            date = datetime.datetime.strptime(month_str.strip(), "%b-%Y")
            # Use the 1st of the month as our canonical date
            date = date.date().replace(day=1)
        except ValueError:
            continue

        rural    = row[4]   # Rural index
        urban    = row[6]   # Urban index
        combined = row[8]   # Combined index

        for indicator_code, value in [
            ("CPI_RURAL",    rural),
            ("CPI_URBAN",    urban),
            ("CPI_COMBINED", combined),
        ]:
            if isinstance(value, (int, float)):
                records.append({
                    "date":           date,
                    "indicator_code": indicator_code,
                    "value":          float(value),
                })

    df = pd.DataFrame(records)
    logger.info(f"  CPI: parsed {len(df)} rows across Rural/Urban/Combined")
    return df


# ------------------------------------------------------------------ #
#  PARSER 2 — FOREX RESERVES                                           #
# ------------------------------------------------------------------ #

def parse_forex(filepath: Path) -> pd.DataFrame:
    """
    Returns tidy DataFrame with columns: date, indicator_code, value
    Extracts Total Reserves in USD Millions (column index 3).
    Converts to USD Billions to match our warehouse unit.
    """
    logger.info(f"Parsing Forex Reserves from {filepath.name}")

    records = []
    # Use openpyxl directly — pandas struggles with DBIE merged header rows
    from openpyxl import load_workbook
    wb = load_workbook(filepath, read_only=True)
    ws = wb.active

    for row in ws.iter_rows(values_only=True):
        date_val = row[1]
        usd_millions = row[3]

        if not isinstance(date_val, datetime.datetime):
            continue
        if not isinstance(usd_millions, (int, float)):
            continue

        # Convert USD millions → USD billions (our warehouse unit)
        usd_billions = round(usd_millions / 1000, 3)

        records.append({
            "date":           date_val.date(),
            "indicator_code": "FOREX_RESERVES",
            "value":          usd_billions,
        })

    df = pd.DataFrame(records)
    logger.info(f"  Forex: parsed {len(df)} weekly observations")
    return df


# ------------------------------------------------------------------ #
#  PARSER 3 — REPO RATE                                                #
# ------------------------------------------------------------------ #

def parse_repo(filepath: Path) -> pd.DataFrame:
    """
    Returns tidy DataFrame with columns: date, indicator_code, value

    The LAF file has auction-level data. We extract the variable rate
    cut-off (col index 18) which reflects the effective policy rate,
    then resample to month-end to get one rate per month.

    Why resample rather than use every auction?
    - RBI changes policy rate only at MPC meetings (~6x per year)
    - Daily auction noise adds no signal for macro anomaly detection
    - Monthly frequency matches CPI, WPI, credit growth series
    """
    logger.info(f"Parsing Repo Rate from {filepath.name}")

    from openpyxl import load_workbook
    wb = load_workbook(filepath, read_only=True)
    ws = wb.active

    records = []
    for row in ws.iter_rows(values_only=True):
        date_val = row[1]
        # Column 18 = Variable Repo cut-off rate (%)
        # Column 6  = Fixed Repo cut-off rate (%)
        var_rate   = row[18]
        fixed_rate = row[6]

        if not isinstance(date_val, datetime.datetime):
            continue

        # Use variable rate if available and looks like a real rate (4–10%)
        # Otherwise fall back to fixed rate
        rate = None
        if isinstance(var_rate, float) and 4.0 <= var_rate <= 10.0:
            rate = var_rate
        elif isinstance(fixed_rate, float) and 4.0 <= fixed_rate <= 10.0:
            rate = fixed_rate

        if rate is not None:
            records.append({
                "date":  date_val.date(),
                "rate":  rate,
            })

    if not records:
        logger.warning("  No valid repo rate rows found — check column indices")
        return pd.DataFrame()

    df = pd.DataFrame(records)
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()

    # Resample to month-end: take the last observed rate of each month
    monthly = df["rate"].resample("M").last().dropna().reset_index()
    monthly.columns = ["date", "value"]
    monthly["date"] = monthly["date"].dt.date
    monthly["indicator_code"] = "REPO_RATE"

    logger.info(f"  Repo Rate: {len(monthly)} monthly observations after resampling")
    return monthly[["date", "indicator_code", "value"]]


# ------------------------------------------------------------------ #
#  LOADER — writes any tidy DataFrame to fact_macro_series             #
# ------------------------------------------------------------------ #

def load_to_warehouse(engine, df: pd.DataFrame, source_code: str,
                      geo_code: str, indicators: dict,
                      sources: dict, geos: dict):

    source_id = sources[source_code]
    geo_id    = geos[geo_code]

    inserted = 0
    skipped  = 0

    for _, row in df.iterrows():
        indicator_code = row["indicator_code"]

        if indicator_code not in indicators:
            logger.warning(f"  Unknown indicator: {indicator_code} — skipping")
            continue

        indicator_id = indicators[indicator_code]
        time_id      = upsert_time_dim(engine, row["date"])

        sql = text("""
            INSERT INTO fact_macro_series
                (indicator_id, time_id, source_id, geo_id,
                 value, value_raw, data_date)
            VALUES
                (:indicator_id, :time_id, :source_id, :geo_id,
                 :value, :value_raw, :data_date)
            ON CONFLICT (indicator_id, time_id, source_id, geo_id)
            DO NOTHING
        """)

        with engine.begin() as conn:
            result = conn.execute(sql, {
                "indicator_id": indicator_id,
                "time_id":      time_id,
                "source_id":    source_id,
                "geo_id":       geo_id,
                "value":        row["value"],
                "value_raw":    row["value"],
                "data_date":    row["date"],
            })
            if result.rowcount > 0:
                inserted += 1
            else:
                skipped += 1

    logger.info(f"  Loaded: {inserted} inserted, {skipped} skipped (duplicates)")


# ------------------------------------------------------------------ #
#  MAIN                                                                #
# ------------------------------------------------------------------ #

def main():
    logger.info("=== RBI DBIE Ingestion Start ===")

    engine = get_engine()
    indicators, sources, geos = get_dim_ids(engine)

    # --- CPI ---
    cpi_df = parse_cpi(DATA_DIR / "cpi_raw.xlsx")
    if not cpi_df.empty:
        load_to_warehouse(engine, cpi_df, "RBI_DBIE", "IND",
                          indicators, sources, geos)

    # --- Forex Reserves ---
    forex_df = parse_forex(DATA_DIR / "forex_raw.xlsx")
    if not forex_df.empty:
        load_to_warehouse(engine, forex_df, "RBI_DBIE", "IND",
                          indicators, sources, geos)

    # --- Repo Rate ---
    repo_df = parse_repo(DATA_DIR / "repo_raw.xlsx")
    if not repo_df.empty:
        load_to_warehouse(engine, repo_df, "RBI_DBIE", "IND",
                          indicators, sources, geos)

    logger.info("=== RBI DBIE Ingestion Complete ===")

    # Print summary
    from sqlalchemy import text as t
    with engine.connect() as conn:
        result = conn.execute(t("""
            SELECT i.indicator_code, COUNT(*) as rows, 
                   MIN(f.data_date) as earliest,
                   MAX(f.data_date) as latest
            FROM fact_macro_series f
            JOIN dim_indicator i ON f.indicator_id = i.indicator_id
            GROUP BY i.indicator_code
            ORDER BY i.indicator_code
        """)).fetchall()
    
    logger.info("=== Warehouse Summary ===")
    for row in result:
        logger.info(f"  {row[0]:<20} {row[1]:>6} rows | {row[2]} → {row[3]}")


if __name__ == "__main__":
    main()