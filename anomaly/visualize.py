"""
Generates anomaly visualization plots and saves them to /anomaly/plots/
These images are embedded in the README.
"""

import os
import sys
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from sqlalchemy import text
from loguru import logger

sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'ingestion'))
from db import get_engine

PLOTS_DIR = os.path.join(os.path.dirname(__file__), "plots")
os.makedirs(PLOTS_DIR, exist_ok=True)

plt.style.use("seaborn-v0_8-whitegrid")
COLORS = {
    "series":    "#2563eb",
    "outlier":   "#dc2626",
    "break":     "#16a34a",
    "threshold": "#f59e0b",
}


def load_series_with_flags(engine, indicator_code: str) -> pd.DataFrame:
    sql = text("""
        SELECT f.data_date, f.value, f.is_outlier, f.is_structural_break
        FROM fact_macro_series f
        JOIN dim_indicator i ON f.indicator_id = i.indicator_id
        WHERE i.indicator_code = :code
        ORDER BY f.data_date
    """)
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, params={"code": indicator_code})
    df["data_date"] = pd.to_datetime(df["data_date"])
    return df


def load_anomaly_results(engine, indicator_code: str) -> pd.DataFrame:
    sql = text("""
        SELECT data_date, method, anomaly_type, anomaly_score, notes
        FROM anomaly_results
        WHERE indicator_code = :code
        ORDER BY data_date
    """)
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, params={"code": indicator_code})
    df["data_date"] = pd.to_datetime(df["data_date"])
    return df


def plot_cpi_anomalies(engine):
    logger.info("Plotting CPI anomalies...")
    df     = load_series_with_flags(engine, "CPI_COMBINED")
    breaks = load_anomaly_results(engine, "CPI_COMBINED")

    fig, axes = plt.subplots(2, 1, figsize=(14, 9), sharex=True)
    fig.suptitle("CPI Combined — Anomaly Detection Results",
                 fontsize=14, fontweight="bold", y=0.98)

    # --- Top panel: raw index with outliers ---
    ax1 = axes[0]
    ax1.plot(df["data_date"], df["value"],
             color=COLORS["series"], linewidth=1.5, label="CPI Index")

    outliers = df[df["is_outlier"]]
    ax1.scatter(outliers["data_date"], outliers["value"],
                color=COLORS["outlier"], zorder=5, s=60,
                label=f"Z-score outliers (n={len(outliers)})")

    ax1.set_ylabel("CPI Index (2012=100)")
    ax1.set_title("Raw Index Values with Point Outliers")
    ax1.legend(loc="upper left", fontsize=9)

    # --- Bottom panel: structural breaks ---
    ax2 = axes[1]
    ax2.plot(df["data_date"], df["value"],
             color=COLORS["series"], linewidth=1.5, alpha=0.7)

    chow_breaks = breaks[breaks["method"] == "CHOW"]
    pelt_breaks = breaks[breaks["method"] == "PELT"]

    for _, row in chow_breaks.iterrows():
        ax2.axvline(row["data_date"], color=COLORS["break"],
                    linewidth=2, alpha=0.8, linestyle="--")
        label = row["notes"].split("at ")[-1].split(",")[0] if "at " in str(row["notes"]) else ""
        ax2.text(row["data_date"], ax2.get_ylim()[0] if ax2.get_ylim()[0] != 0 else df["value"].min(),
                 label, rotation=45, fontsize=7,
                 color=COLORS["break"], ha="left", va="bottom")

    for _, row in pelt_breaks.iterrows():
        ax2.axvline(row["data_date"], color=COLORS["threshold"],
                    linewidth=1.5, alpha=0.6, linestyle=":")

    from matplotlib.lines import Line2D
    legend_elements = [
        Line2D([0], [0], color=COLORS["break"],    linestyle="--", label="Chow break (significant)"),
        Line2D([0], [0], color=COLORS["threshold"], linestyle=":",  label="PELT breakpoint"),
    ]
    ax2.legend(handles=legend_elements, loc="upper left", fontsize=9)
    ax2.set_ylabel("CPI Index (2012=100)")
    ax2.set_title("Structural Breaks — Chow Test & PELT")
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax2.xaxis.set_major_locator(mdates.YearLocator())

    plt.tight_layout()
    path = os.path.join(PLOTS_DIR, "cpi_anomalies.png")
    plt.savefig(path, dpi=150, bbox_inches="tight")
    plt.close()
    logger.info(f"  Saved: {path}")


def plot_forex_anomalies(engine):
    logger.info("Plotting Forex anomalies...")
    df     = load_series_with_flags(engine, "FOREX_RESERVES")
    breaks = load_anomaly_results(engine, "FOREX_RESERVES")

    fig, ax = plt.subplots(figsize=(14, 5))
    fig.suptitle("India Forex Reserves — Structural Breaks (PELT + Chow)",
                 fontsize=14, fontweight="bold")

    ax.fill_between(df["data_date"], df["value"],
                    alpha=0.15, color=COLORS["series"])
    ax.plot(df["data_date"], df["value"],
            color=COLORS["series"], linewidth=1.2)

    chow_breaks = breaks[breaks["method"] == "CHOW"]
    pelt_breaks = breaks[breaks["method"] == "PELT"]

    for _, row in chow_breaks.iterrows():
        ax.axvline(row["data_date"], color=COLORS["break"],
                   linewidth=2, linestyle="--", alpha=0.9)

    for _, row in pelt_breaks.iterrows():
        ax.axvline(row["data_date"], color=COLORS["threshold"],
                   linewidth=1.5, linestyle=":", alpha=0.7)

    ax.set_ylabel("Forex Reserves (USD Billion)")
    ax.set_xlabel("Date")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.xaxis.set_major_locator(mdates.YearLocator(2))

    from matplotlib.lines import Line2D
    legend_elements = [
        Line2D([0], [0], color=COLORS["series"],   linewidth=2,  label="Forex Reserves"),
        Line2D([0], [0], color=COLORS["break"],    linestyle="--", label="Chow break"),
        Line2D([0], [0], color=COLORS["threshold"], linestyle=":", label="PELT breakpoint"),
    ]
    ax.legend(handles=legend_elements, fontsize=9)

    plt.tight_layout()
    path = os.path.join(PLOTS_DIR, "forex_anomalies.png")
    plt.savefig(path, dpi=150, bbox_inches="tight")
    plt.close()
    logger.info(f"  Saved: {path}")


def plot_usdinr_anomalies(engine):
    logger.info("Plotting USD/INR anomalies...")
    df      = load_series_with_flags(engine, "USD_INR")
    breaks  = load_anomaly_results(engine, "USD_INR")
    outliers = df[df["is_outlier"]]

    fig, ax = plt.subplots(figsize=(14, 5))
    fig.suptitle("USD/INR Exchange Rate — Outliers & Structural Breaks",
                 fontsize=14, fontweight="bold")

    ax.plot(df["data_date"], df["value"],
            color=COLORS["series"], linewidth=1.0, alpha=0.8)
    ax.scatter(outliers["data_date"], outliers["value"],
               color=COLORS["outlier"], zorder=5, s=40,
               label=f"Outliers (n={len(outliers)})")

    for _, row in breaks[breaks["method"] == "PELT"].iterrows():
        ax.axvline(row["data_date"], color=COLORS["threshold"],
                   linewidth=1.5, linestyle=":", alpha=0.7)

    ax.set_ylabel("INR per USD")
    ax.set_xlabel("Date")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.legend(fontsize=9)

    plt.tight_layout()
    path = os.path.join(PLOTS_DIR, "usdinr_anomalies.png")
    plt.savefig(path, dpi=150, bbox_inches="tight")
    plt.close()
    logger.info(f"  Saved: {path}")


def main():
    logger.info("=== Generating Anomaly Plots ===")
    engine = get_engine()
    plot_cpi_anomalies(engine)
    plot_forex_anomalies(engine)
    plot_usdinr_anomalies(engine)
    logger.info(f"All plots saved to: {PLOTS_DIR}")


if __name__ == "__main__":
    main()