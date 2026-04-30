"""
FRED Ingestion Script
Pulls the following series into fact_macro_series:
  - FOREX_RESERVES : FREDGRAPH series RRFSBRIC (India forex reserves, USD bn)
  - USD_INR        : DEXINUS (USD to INR daily exchange rate)
"""

import os
import datetime
import pandas as pd
from fredapi import Fred
from sqlalchemy import text
from dotenv import load_dotenv
from loguru import logger

from db import get_engine, get_dim_ids, upsert_time_dim

load_dotenv()

# FRED series codes mapped to our indicator codes
FRED_SERIES = {
    "RIFLPBCIANM": "FOREX_RESERVES",  # India foreign exchange reserves (USD bn) — active series
    "DEXINUS":     "USD_INR",          # USD to INR — still active
}

def fetch_fred_series(fred_client, series_id: str, start: str) -> pd.Series:
    logger.info(f"Fetching FRED series: {series_id} from {start}")
    data = fred_client.get_series(series_id, observation_start=start)
    data = data.dropna()
    logger.info(f"  Got {len(data)} observations")
    return data


def ingest_series(engine, fred_data: pd.Series, indicator_code: str,
                  source_code: str, geo_code: str, indicators, sources, geos):

    indicator_id = indicators[indicator_code]
    source_id    = sources[source_code]
    geo_id       = geos[geo_code]

    rows_inserted = 0
    rows_skipped  = 0

    for date_val, value in fred_data.items():
        # date_val comes as pandas Timestamp
        date_only = date_val.date() if hasattr(date_val, 'date') else date_val

        time_id = upsert_time_dim(engine, date_only)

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
                "value":        float(value),
                "value_raw":    float(value),
                "data_date":    date_only,
            })
            if result.rowcount > 0:
                rows_inserted += 1
            else:
                rows_skipped += 1

    logger.info(f"  {indicator_code}: inserted {rows_inserted}, skipped {rows_skipped} (duplicates)")


def main():
    logger.info("=== FRED Ingestion Start ===")

    api_key = os.getenv("FRED_API_KEY")
    if not api_key or api_key == "your_fred_api_key_here":
        raise ValueError("FRED_API_KEY not set in .env")

    fred    = Fred(api_key=api_key)
    engine  = get_engine()
    indicators, sources, geos = get_dim_ids(engine)

    start_date = "2015-01-01"

    # USD/INR exchange rate — daily, definitely active
    usdinr_data = fetch_fred_series(fred, "DEXINUS", start_date)
    ingest_series(engine, usdinr_data, "USD_INR",
                  "FRED", "IND", indicators, sources, geos)

    logger.info("Skipping FOREX_RESERVES — will ingest from RBI DBIE in rbi_ingest.py")
    logger.info("=== FRED Ingestion Complete ===")


if __name__ == "__main__":
    main()

