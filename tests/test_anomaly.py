"""
Tests that validate the anomaly detection pipeline ran correctly.
"""
import pytest
from sqlalchemy import text


def test_anomaly_results_not_empty(db_conn):
    """Anomaly detection must have produced results."""
    result = db_conn.execute(
        text("SELECT COUNT(*) FROM anomaly_results")
    ).scalar()
    assert result > 0, "No anomaly results found — run detect.py first"


def test_all_three_methods_present(db_conn):
    """Z-score, PELT, and Chow test must all have results."""
    result = db_conn.execute(text("""
        SELECT DISTINCT method FROM anomaly_results
    """)).fetchall()
    methods = {row[0] for row in result}
    assert "ZSCORE" in methods, "Z-score results missing"
    assert "PELT"   in methods, "PELT results missing"
    assert "CHOW"   in methods, "Chow test results missing"


def test_covid_break_detected(db_conn):
    """COVID (March 2020) must be flagged as a structural break."""
    result = db_conn.execute(text("""
        SELECT COUNT(*) FROM anomaly_results
        WHERE method = 'CHOW'
          AND data_date = '2020-03-01'
    """)).scalar()
    assert result > 0, "COVID break not detected by Chow test"


def test_demonetization_break_detected(db_conn):
    """Demonetization (Nov 2016) must be flagged as a structural break."""
    result = db_conn.execute(text("""
        SELECT COUNT(*) FROM anomaly_results
        WHERE method = 'CHOW'
          AND data_date = '2016-11-01'
    """)).scalar()
    assert result > 0, "Demonetization break not detected"


def test_fact_outlier_flags_set(db_conn):
    """fact_macro_series must have some rows flagged as outliers."""
    result = db_conn.execute(text("""
        SELECT COUNT(*) FROM fact_macro_series
        WHERE is_outlier = TRUE
    """)).scalar()
    assert result > 0, "No outlier flags set on fact table"


def test_fact_structural_break_flags_set(db_conn):
    """fact_macro_series must have some rows flagged as structural breaks."""
    result = db_conn.execute(text("""
        SELECT COUNT(*) FROM fact_macro_series
        WHERE is_structural_break = TRUE
    """)).scalar()
    assert result > 0, "No structural break flags set on fact table"


def test_anomaly_scores_are_positive(db_conn):
    """All anomaly scores must be non-negative."""
    result = db_conn.execute(text("""
        SELECT COUNT(*) FROM anomaly_results
        WHERE anomaly_score < 0
    """)).scalar()
    assert result == 0, f"Found {result} negative anomaly scores"


@pytest.mark.parametrize("indicator", [
    "CPI_COMBINED",
    "FOREX_RESERVES",
    "USD_INR",
])
def test_each_indicator_has_anomalies(db_conn, indicator):
    """Every analysed indicator must have at least one anomaly."""
    result = db_conn.execute(text("""
        SELECT COUNT(*) FROM anomaly_results
        WHERE indicator_code = :code
    """), {"code": indicator}).scalar()
    assert result > 0, f"No anomalies found for {indicator}"