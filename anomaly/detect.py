"""
Anomaly Detection Pipeline
Three methods applied to Indian macro time series:
  1. Z-score         — point outlier detection
  2. PELT            — structural break detection (changepoint)
  3. Chow test       — break significance at known candidate dates
Results written back to anomaly_results table and fact_macro_series flags.
"""

import datetime
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from loguru import logger
import ruptures as rpt
from scipy import stats
import sys
import os

# Add ingestion folder to path so we can reuse db.py
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'ingestion'))
from db import get_engine


# ------------------------------------------------------------------ #
#  DATA LOADER                                                         #
# ------------------------------------------------------------------ #

def load_series(engine, indicator_code: str) -> pd.DataFrame:
    """Load a single indicator as a clean time series DataFrame."""
    sql = text("""
        SELECT f.data_date, f.value, f.series_id
        FROM fact_macro_series f
        JOIN dim_indicator i ON f.indicator_id = i.indicator_id
        WHERE i.indicator_code = :code
        ORDER BY f.data_date
    """)
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, params={"code": indicator_code})
    df["data_date"] = pd.to_datetime(df["data_date"])
    df = df.dropna(subset=["value"]).reset_index(drop=True)
    logger.info(f"Loaded {len(df)} rows for {indicator_code}")
    return df


# ------------------------------------------------------------------ #
#  METHOD 1 — Z-SCORE OUTLIER DETECTION                               #
# ------------------------------------------------------------------ #

def detect_zscore(df: pd.DataFrame, indicator_code: str,
                  threshold: float = 3.0) -> pd.DataFrame:
    """
    Flag observations where the value is more than `threshold`
    standard deviations from the rolling mean.
    Uses a 12-period rolling window so it adapts to trend.
    
    Why rolling instead of global Z-score?
    A global Z-score on CPI would miss outliers in the recent high-
    inflation period because the long-run mean pulls the score down.
    Rolling Z-score is locally sensitive.
    """
    df = df.copy()
    window = 12

    df["rolling_mean"] = df["value"].rolling(window, min_periods=4).mean()
    df["rolling_std"]  = df["value"].rolling(window, min_periods=4).std()
    df["zscore"] = (
        (df["value"] - df["rolling_mean"])
        / df["rolling_std"].replace(0, np.nan)
    )
    df["is_outlier"] = df["zscore"].abs() > threshold

    outliers = df[df["is_outlier"]]
    logger.info(f"  Z-score ({indicator_code}): {len(outliers)} outliers "
                f"at threshold {threshold}σ")

    results = []
    for _, row in outliers.iterrows():
        results.append({
            "series_id":      int(row["series_id"]),
            "indicator_code": indicator_code,
            "detection_date": datetime.date.today(),
            "data_date":      row["data_date"].date(),
            "method":         "ZSCORE",
            "anomaly_type":   "outlier",
            "anomaly_score":  round(abs(float(row["zscore"])), 4),
            "threshold_used": threshold,
            "notes":          f"Rolling {window}-period Z-score",
        })
    return pd.DataFrame(results)


# ------------------------------------------------------------------ #
#  METHOD 2 — PELT STRUCTURAL BREAK DETECTION                         #
# ------------------------------------------------------------------ #

def detect_pelt(df: pd.DataFrame, indicator_code: str,
                penalty: float = 10.0) -> pd.DataFrame:
    """
    PELT (Pruned Exact Linear Time) algorithm detects the optimal
    set of changepoints in the series — moments where the statistical
    properties (mean, variance) shift permanently.
    
    Why PELT for macro data?
    Macro regimes shift — pre/post demonetization CPI behaves
    differently, pre/post COVID repo rate policy changed. PELT finds
    these transitions without requiring you to specify them in advance.
    
    penalty: higher = fewer breakpoints detected. 10 is conservative,
    appropriate for monthly macro series.
    """
    signal = df["value"].values.astype(float)

    # Use RBF cost (captures both mean and variance shifts)
    algo = rpt.Pelt(model="rbf").fit(signal)
    breakpoints = algo.predict(pen=penalty)
    # PELT returns the index AFTER the break; last element is len(signal)
    breakpoints = [bp for bp in breakpoints if bp < len(df)]

    logger.info(f"  PELT ({indicator_code}): {len(breakpoints)} breakpoints "
                f"detected at penalty={penalty}")

    results = []
    for bp_idx in breakpoints:
        row = df.iloc[bp_idx]
        # Score = normalized distance from series mean at breakpoint
        score = round(abs(float(row["value"]) - float(df["value"].mean()))
                      / float(df["value"].std()), 4)
        results.append({
            "series_id":      int(row["series_id"]),
            "indicator_code": indicator_code,
            "detection_date": datetime.date.today(),
            "data_date":      row["data_date"].date(),
            "method":         "PELT",
            "anomaly_type":   "structural_break",
            "anomaly_score":  score,
            "threshold_used": penalty,
            "notes":          f"PELT RBF model, penalty={penalty}",
        })
    return pd.DataFrame(results)


# ------------------------------------------------------------------ #
#  METHOD 3 — CHOW TEST                                               #
# ------------------------------------------------------------------ #

def chow_test(y: np.ndarray, split_idx: int) -> float:
    """
    Chow test: tests whether coefficients of a linear regression
    are the same in two sub-periods.
    Returns the p-value — low p-value means the break is significant.
    
    Why Chow test alongside PELT?
    PELT finds WHERE breaks are. Chow test confirms WHETHER a break
    at a specific known date (e.g. COVID announcement, demonetization)
    is statistically significant. Together they give both data-driven
    discovery and hypothesis confirmation.
    """
    n = len(y)
    x = np.arange(n).reshape(-1, 1)
    x_with_const = np.column_stack([np.ones(n), x])

    # Full model RSS
    _, rss_full, _, _ = np.linalg.lstsq(x_with_const, y, rcond=None)

    # Sub-period 1
    y1 = y[:split_idx]
    x1 = x_with_const[:split_idx]
    _, rss1, _, _ = np.linalg.lstsq(x1, y1, rcond=None)

    # Sub-period 2
    y2 = y[split_idx:]
    x2 = x_with_const[split_idx:]
    _, rss2, _, _ = np.linalg.lstsq(x2, y2, rcond=None)

    # Handle scalar vs array RSS
    def scalar(r):
        if hasattr(r, '__len__') and len(r) > 0:
            return float(r[0])
        return float(r) if r else 0.0

    rss_f  = scalar(rss_full)
    rss_r  = scalar(rss1) + scalar(rss2)
    k      = 2   # number of parameters (intercept + slope)

    if rss_r == 0:
        return 1.0

    f_stat = ((rss_f - rss_r) / k) / (rss_r / (n - 2 * k))
    p_value = 1 - stats.f.cdf(f_stat, k, n - 2 * k)
    return float(p_value)


def detect_chow(df: pd.DataFrame, indicator_code: str,
                candidate_dates: list) -> pd.DataFrame:
    """
    Run Chow test at each candidate break date.
    candidate_dates: list of (date_str, label) tuples
    """
    signal = df["value"].values.astype(float)
    results = []

    for date_str, label in candidate_dates:
        break_date = pd.Timestamp(date_str)
        idx = df[df["data_date"] <= break_date].index
        if len(idx) == 0 or idx[-1] < 5 or idx[-1] > len(df) - 5:
            continue
        split_idx = idx[-1] + 1

        p_value = chow_test(signal, split_idx)
        is_significant = p_value < 0.05

        logger.info(f"  Chow ({indicator_code}) @ {date_str} [{label}]: "
                    f"p={p_value:.4f} {'*** SIGNIFICANT' if is_significant else ''}")

        if is_significant:
            row = df.iloc[split_idx]
            results.append({
                "series_id":      int(row["series_id"]),
                "indicator_code": indicator_code,
                "detection_date": datetime.date.today(),
                "data_date":      break_date.date(),
                "method":         "CHOW",
                "anomaly_type":   "structural_break",
                "anomaly_score":  round(1 - p_value, 4),
                "threshold_used": 0.05,
                "notes":          f"Chow test at {label}, p={p_value:.4f}",
            })

    return pd.DataFrame(results)


# ------------------------------------------------------------------ #
#  RESULTS WRITER                                                      #
# ------------------------------------------------------------------ #

def save_results(engine, results_df: pd.DataFrame):
    """Write anomaly results to anomaly_results table."""
    if results_df.empty:
        return

    sql = text("""
        INSERT INTO anomaly_results
            (series_id, indicator_code, detection_date, data_date,
             method, anomaly_type, anomaly_score, threshold_used, notes)
        VALUES
            (:series_id, :indicator_code, :detection_date, :data_date,
             :method, :anomaly_type, :anomaly_score, :threshold_used, :notes)
        ON CONFLICT DO NOTHING
    """)

    inserted = 0
    with engine.begin() as conn:
        for _, row in results_df.iterrows():
            conn.execute(sql, row.to_dict())
            inserted += 1

    logger.info(f"  Saved {inserted} anomaly results to DB")


def update_fact_flags(engine, results_df: pd.DataFrame):
    """
    Back-propagate anomaly flags onto fact_macro_series
    so Grafana can query WHERE is_outlier = TRUE directly.
    """
    if results_df.empty:
        return

    outlier_ids = results_df[
        results_df["anomaly_type"] == "outlier"
    ]["series_id"].tolist()

    break_ids = results_df[
        results_df["anomaly_type"] == "structural_break"
    ]["series_id"].tolist()

    with engine.begin() as conn:
        if outlier_ids:
            conn.execute(text("""
                UPDATE fact_macro_series
                SET is_outlier = TRUE
                WHERE series_id = ANY(:ids)
            """), {"ids": outlier_ids})

        if break_ids:
            conn.execute(text("""
                UPDATE fact_macro_series
                SET is_structural_break = TRUE
                WHERE series_id = ANY(:ids)
            """), {"ids": break_ids})

    logger.info(f"  Updated flags: {len(outlier_ids)} outliers, "
                f"{len(break_ids)} structural breaks")


# ------------------------------------------------------------------ #
#  MAIN                                                                #
# ------------------------------------------------------------------ #

def main():
    logger.info("=== Anomaly Detection Pipeline Start ===")
    engine = get_engine()
    all_results = []

    # Known macro shock dates for Chow test
    # These are the events we EXPECT to find breaks around
    SHOCK_DATES = [
        ("2016-11-01", "Demonetization"),
        ("2020-03-01", "COVID lockdown"),
        ("2022-01-01", "Post-COVID inflation surge"),
        ("2023-04-01", "RBI rate pause"),
    ]

    # --- CPI Combined ---
    logger.info("--- CPI_COMBINED ---")
    cpi = load_series(engine, "CPI_COMBINED")
    all_results.append(detect_zscore(cpi, "CPI_COMBINED", threshold=2.5))
    all_results.append(detect_pelt(cpi,   "CPI_COMBINED", penalty=8.0))
    all_results.append(detect_chow(cpi,   "CPI_COMBINED", SHOCK_DATES))

    # --- Forex Reserves ---
    logger.info("--- FOREX_RESERVES ---")
    forex = load_series(engine, "FOREX_RESERVES")
    all_results.append(detect_zscore(forex, "FOREX_RESERVES", threshold=3.0))
    all_results.append(detect_pelt(forex,   "FOREX_RESERVES", penalty=15.0))
    all_results.append(detect_chow(forex,   "FOREX_RESERVES", SHOCK_DATES))

    # --- USD/INR ---
    logger.info("--- USD_INR ---")
    usdinr = load_series(engine, "USD_INR")
    all_results.append(detect_zscore(usdinr, "USD_INR", threshold=3.0))
    all_results.append(detect_pelt(usdinr,   "USD_INR", penalty=20.0))
    all_results.append(detect_chow(usdinr,   "USD_INR", SHOCK_DATES))

    # --- Combine and save ---
    combined = pd.concat([r for r in all_results if not r.empty],
                         ignore_index=True)
    logger.info(f"Total anomalies detected: {len(combined)}")

    save_results(engine, combined)
    update_fact_flags(engine, combined)

    # --- Summary ---
    logger.info("=== Detection Summary ===")
    summary = combined.groupby(["indicator_code", "method"]).size()
    for (indicator, method), count in summary.items():
        logger.info(f"  {indicator:<20} {method:<8} {count} anomalies")

    logger.info("=== Anomaly Detection Complete ===")


if __name__ == "__main__":
    main()