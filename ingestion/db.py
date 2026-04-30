import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv
from loguru import logger

load_dotenv()

def get_engine():
    host     = os.getenv("POSTGRES_HOST", "localhost")
    port     = os.getenv("POSTGRES_PORT", "5432")
    db       = os.getenv("POSTGRES_DB",   "rbi_macro")
    user     = os.getenv("POSTGRES_USER", "rbi_user")
    password = os.getenv("POSTGRES_PASSWORD", "rbi_secure_pass")

    url = f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{db}"
    engine = create_engine(url, pool_pre_ping=True)
    return engine


def get_dim_ids(engine):
    """
    Returns lookup dicts so ingestion scripts can resolve
    indicator/source/geo names to their integer IDs.
    """
    with engine.connect() as conn:
        indicators = conn.execute(
            text("SELECT indicator_code, indicator_id FROM dim_indicator")
        ).fetchall()

        sources = conn.execute(
            text("SELECT source_code, source_id FROM dim_source")
        ).fetchall()

        geos = conn.execute(
            text("SELECT geo_code, geo_id FROM dim_geography")
        ).fetchall()

    return (
        {row[0]: row[1] for row in indicators},
        {row[0]: row[1] for row in sources},
        {row[0]: row[1] for row in geos},
    )


def upsert_time_dim(engine, date_value):
    """
    Insert a date into dim_time if it doesn't exist yet.
    Returns the time_id for that date.
    Handles Indian fiscal year (April = start of FY).
    """
    import datetime

    if isinstance(date_value, str):
        date_value = datetime.date.fromisoformat(date_value)

    year    = date_value.year
    month   = date_value.month
    quarter = (month - 1) // 3 + 1

    # Indian fiscal year: April (month 4) starts new FY
    if month >= 4:
        fiscal_year = f"FY{str(year + 1)[2:]}"   # e.g. FY25
        fiscal_q    = (month - 4) // 3 + 1
    else:
        fiscal_year = f"FY{str(year)[2:]}"
        fiscal_q    = (month + 8) // 3 + 1

    import calendar
    last_day = calendar.monthrange(year, month)[1]
    is_month_end = (date_value.day == last_day)

    month_name = date_value.strftime("%b")  # e.g. 'Jan'

    sql = text("""
        INSERT INTO dim_time
            (date_value, year, quarter, month, month_name,
             fiscal_year, fiscal_quarter, is_month_end)
        VALUES
            (:date_value, :year, :quarter, :month, :month_name,
             :fiscal_year, :fiscal_quarter, :is_month_end)
        ON CONFLICT (date_value) DO NOTHING;

        SELECT time_id FROM dim_time WHERE date_value = :date_value;
    """)

    with engine.begin() as conn:
        result = conn.execute(sql, {
            "date_value":      date_value,
            "year":            year,
            "quarter":         quarter,
            "month":           month,
            "month_name":      month_name,
            "fiscal_year":     fiscal_year,
            "fiscal_quarter":  fiscal_q,
            "is_month_end":    is_month_end,
        }).fetchone()

    return result[0]
