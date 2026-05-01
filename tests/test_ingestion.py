"""
Tests that validate the ingestion pipeline loaded data correctly.
All tests are read-only — they query the DB and assert expectations.
"""
import pytest
from sqlalchemy import text


# ------------------------------------------------------------------ #
#  SCHEMA TESTS                                                        #
# ------------------------------------------------------------------ #

def test_all_tables_exist(db_conn):
    """All 6 schema tables must exist."""
    expected = {
        "fact_macro_series",
        "dim_indicator",
        "dim_time",
        "dim_source",
        "dim_geography",
        "anomaly_results",
    }
    result = db_conn.execute(text("""
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = 'public'
    """)).fetchall()
    actual = {row[0] for row in result}
    assert expected.issubset(actual), \
        f"Missing tables: {expected - actual}"


def test_dim_indicator_seeded(db_conn):
    """All 10 indicators must be present."""
    result = db_conn.execute(
        text("SELECT COUNT(*) FROM dim_indicator")
    ).scalar()
    assert result == 10, f"Expected 10 indicators, got {result}"


def test_dim_source_seeded(db_conn):
    """All 4 sources must be present."""
    result = db_conn.execute(
        text("SELECT COUNT(*) FROM dim_source")
    ).scalar()
    assert result == 4, f"Expected 4 sources, got {result}"


def test_dim_geography_seeded(db_conn):
    result = db_conn.execute(
        text("SELECT COUNT(*) FROM dim_geography")
    ).scalar()
    assert result == 5, f"Expected 5 geographies, got {result}"


# ------------------------------------------------------------------ #
#  DATA VOLUME TESTS                                                   #
# ------------------------------------------------------------------ #

@pytest.mark.parametrize("indicator_code,min_rows", [
    ("CPI_COMBINED",   150),
    ("CPI_RURAL",      150),
    ("CPI_URBAN",      150),
    ("FOREX_RESERVES", 1000),
    ("USD_INR",        2500),
    ("REPO_RATE",       80),
])
def test_indicator_has_minimum_rows(db_conn, indicator_code, min_rows):
    """Each indicator must have at least the expected number of rows."""
    result = db_conn.execute(text("""
        SELECT COUNT(*) FROM fact_macro_series f
        JOIN dim_indicator i ON f.indicator_id = i.indicator_id
        WHERE i.indicator_code = :code
    """), {"code": indicator_code}).scalar()
    assert result >= min_rows, \
        f"{indicator_code}: expected >={min_rows} rows, got {result}"


def test_no_null_values_in_fact(db_conn):
    """fact_macro_series should have no NULL values in the value column."""
    result = db_conn.execute(text("""
        SELECT COUNT(*) FROM fact_macro_series
        WHERE value IS NULL
    """)).scalar()
    assert result == 0, f"Found {result} NULL values in fact_macro_series"


def test_no_duplicate_observations(db_conn):
    """
    The unique constraint on (indicator_id, time_id, source_id, geo_id)
    means duplicates cannot exist — but let's verify explicitly.
    """
    result = db_conn.execute(text("""
        SELECT COUNT(*) FROM (
            SELECT indicator_id, time_id, source_id, geo_id, COUNT(*)
            FROM fact_macro_series
            GROUP BY indicator_id, time_id, source_id, geo_id
            HAVING COUNT(*) > 1
        ) dupes
    """)).scalar()
    assert result == 0, f"Found {result} duplicate observations"


# ------------------------------------------------------------------ #
#  DATE RANGE TESTS                                                    #
# ------------------------------------------------------------------ #

def test_cpi_starts_before_2014(db_conn):
    """CPI data should go back to at least 2013."""
    result = db_conn.execute(text("""
        SELECT MIN(data_date) FROM fact_macro_series f
        JOIN dim_indicator i ON f.indicator_id = i.indicator_id
        WHERE i.indicator_code = 'CPI_COMBINED'
    """)).scalar()
    assert str(result) < "2014-01-01", \
        f"CPI starts too late: {result}"


def test_forex_starts_before_2005(db_conn):
    """Forex reserves should go back to at least 2004."""
    result = db_conn.execute(text("""
        SELECT MIN(data_date) FROM fact_macro_series f
        JOIN dim_indicator i ON f.indicator_id = i.indicator_id
        WHERE i.indicator_code = 'FOREX_RESERVES'
    """)).scalar()
    assert str(result) < "2005-01-01", \
        f"Forex starts too late: {result}"


# ------------------------------------------------------------------ #
#  DIM_TIME TESTS                                                      #
# ------------------------------------------------------------------ #

def test_dim_time_indian_fiscal_year(db_conn):
    """April should be Q1 of the Indian fiscal year."""
    result = db_conn.execute(text("""
        SELECT fiscal_quarter FROM dim_time
        WHERE date_value = '2020-04-01'
    """)).scalar()
    assert result == 1, \
        f"April should be fiscal Q1, got Q{result}"


def test_dim_time_march_is_q4(db_conn):
    """March should be Q4 of the Indian fiscal year."""
    result = db_conn.execute(text("""
        SELECT fiscal_quarter FROM dim_time
        WHERE date_value = '2020-03-01'
    """)).scalar()
    assert result == 4, \
        f"March should be fiscal Q4, got Q{result}"


def test_dim_time_fiscal_year_label(db_conn):
    """FY label for April 2023 should be FY24."""
    result = db_conn.execute(text("""
        SELECT fiscal_year FROM dim_time
        WHERE date_value = '2023-04-01'
    """)).scalar()
    assert result == "FY24", \
        f"Expected FY24, got {result}"