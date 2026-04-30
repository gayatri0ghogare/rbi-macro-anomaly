-- ============================================================
-- RBI Macro Anomaly Detection — Data Warehouse Schema
-- Star schema: 1 fact table + 4 dimension tables
-- ============================================================

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ------------------------------------------------------------
-- DIMENSION 1: dim_indicator
-- What is this data series? (CPI, WPI, repo rate, etc.)
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dim_indicator (
    indicator_id    SERIAL PRIMARY KEY,
    indicator_code  VARCHAR(50)  NOT NULL UNIQUE,  -- e.g. 'CPI_COMBINED'
    indicator_name  VARCHAR(200) NOT NULL,          -- e.g. 'Consumer Price Index - Combined'
    category        VARCHAR(100) NOT NULL,          -- e.g. 'inflation', 'monetary', 'external'
    unit            VARCHAR(50)  NOT NULL,          -- e.g. 'index', 'percent', 'usd_billion'
    frequency       VARCHAR(20)  NOT NULL,          -- e.g. 'monthly', 'weekly', 'quarterly'
    description     TEXT,
    created_at      TIMESTAMP DEFAULT NOW()
);

-- ------------------------------------------------------------
-- DIMENSION 2: dim_time
-- When was this recorded? Pre-populated calendar table.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dim_time (
    time_id         SERIAL PRIMARY KEY,
    date_value      DATE        NOT NULL UNIQUE,
    year            SMALLINT    NOT NULL,
    quarter         SMALLINT    NOT NULL,  -- 1 to 4
    month           SMALLINT,              -- NULL for quarterly/annual series
    month_name      VARCHAR(10),
    fiscal_year     VARCHAR(10) NOT NULL,  -- e.g. 'FY2024' (Apr-Mar, Indian fiscal)
    fiscal_quarter  SMALLINT    NOT NULL,  -- Indian FY: Q1=Apr-Jun
    is_month_end    BOOLEAN     DEFAULT FALSE
);

-- ------------------------------------------------------------
-- DIMENSION 3: dim_source
-- Where did this data come from?
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dim_source (
    source_id       SERIAL PRIMARY KEY,
    source_code     VARCHAR(50)  NOT NULL UNIQUE,  -- e.g. 'RBI_DBIE', 'FRED', 'MOSPI'
    source_name     VARCHAR(200) NOT NULL,
    source_url      TEXT,
    api_endpoint    TEXT,
    notes           TEXT,
    created_at      TIMESTAMP DEFAULT NOW()
);

-- ------------------------------------------------------------
-- DIMENSION 4: dim_geography
-- Which geography does this series represent?
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dim_geography (
    geo_id          SERIAL PRIMARY KEY,
    geo_code        VARCHAR(20)  NOT NULL UNIQUE,  -- e.g. 'IND', 'IND_RURAL', 'USA'
    geo_name        VARCHAR(100) NOT NULL,
    geo_type        VARCHAR(50)  NOT NULL,          -- 'national', 'regional', 'global'
    parent_geo_code VARCHAR(20)                     -- e.g. IND_RURAL parent = IND
);

-- ------------------------------------------------------------
-- FACT TABLE: fact_macro_series
-- The actual numbers. Every row = one indicator value at one point in time.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS fact_macro_series (
    series_id       BIGSERIAL PRIMARY KEY,
    indicator_id    INT         NOT NULL REFERENCES dim_indicator(indicator_id),
    time_id         INT         NOT NULL REFERENCES dim_time(time_id),
    source_id       INT         NOT NULL REFERENCES dim_source(source_id),
    geo_id          INT         NOT NULL REFERENCES dim_geography(geo_id),

    -- The actual value
    value           NUMERIC(18, 6),
    value_raw       NUMERIC(18, 6),  -- original before any transformation
    is_revised      BOOLEAN     DEFAULT FALSE,  -- RBI often revises past data

    -- Ingestion metadata
    ingested_at     TIMESTAMP   DEFAULT NOW(),
    data_date       DATE        NOT NULL,       -- the actual date of the observation

    -- Anomaly flags (populated by anomaly detection step)
    is_outlier          BOOLEAN DEFAULT FALSE,
    is_structural_break BOOLEAN DEFAULT FALSE,
    anomaly_score       NUMERIC(10, 6),
    anomaly_method      VARCHAR(50),  -- which method flagged it

    -- Prevent duplicate ingestion
    UNIQUE (indicator_id, time_id, source_id, geo_id)
);

-- ------------------------------------------------------------
-- ANOMALY RESULTS TABLE
-- Stores detailed anomaly detection results separately
-- so we don't bloat the fact table
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS anomaly_results (
    result_id       BIGSERIAL PRIMARY KEY,
    series_id       BIGINT      REFERENCES fact_macro_series(series_id),
    indicator_code  VARCHAR(50) NOT NULL,
    detection_date  DATE        NOT NULL,  -- when the anomaly was detected
    data_date       DATE        NOT NULL,  -- which data point is anomalous
    method          VARCHAR(50) NOT NULL,  -- 'PELT', 'CHOW', 'PYOD_IQR', etc.
    anomaly_type    VARCHAR(50) NOT NULL,  -- 'outlier', 'structural_break', 'drift'
    anomaly_score   NUMERIC(10, 6),
    threshold_used  NUMERIC(10, 6),
    is_confirmed    BOOLEAN     DEFAULT FALSE,
    notes           TEXT,
    created_at      TIMESTAMP   DEFAULT NOW()
);

-- ------------------------------------------------------------
-- INDEXES for fast time-series queries
-- ------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_fact_indicator  ON fact_macro_series(indicator_id);
CREATE INDEX IF NOT EXISTS idx_fact_time        ON fact_macro_series(time_id);
CREATE INDEX IF NOT EXISTS idx_fact_data_date   ON fact_macro_series(data_date);
CREATE INDEX IF NOT EXISTS idx_fact_outlier     ON fact_macro_series(is_outlier) WHERE is_outlier = TRUE;
CREATE INDEX IF NOT EXISTS idx_anomaly_method   ON anomaly_results(method);
CREATE INDEX IF NOT EXISTS idx_anomaly_date     ON anomaly_results(data_date);

-- ------------------------------------------------------------
-- SEED DATA: dimension tables
-- ------------------------------------------------------------

INSERT INTO dim_source (source_code, source_name, source_url, api_endpoint) VALUES
    ('RBI_DBIE',  'RBI Database of Indian Economy',       'https://dbie.rbi.org.in',          'https://api.rbi.org.in/api/v1'),
    ('FRED',      'Federal Reserve Economic Data (FRED)', 'https://fred.stlouisfed.org',       'https://api.stlouisfed.org/fred'),
    ('MOSPI',     'Ministry of Statistics and PI',        'https://mospi.gov.in',              NULL),
    ('MANUAL',    'Manually curated / CSV upload',        NULL,                                NULL)
ON CONFLICT (source_code) DO NOTHING;

INSERT INTO dim_geography (geo_code, geo_name, geo_type, parent_geo_code) VALUES
    ('IND',       'India',              'national', NULL),
    ('IND_RURAL', 'India — Rural',      'regional', 'IND'),
    ('IND_URBAN', 'India — Urban',      'regional', 'IND'),
    ('USA',       'United States',      'national', NULL),
    ('GLOBAL',    'Global / World',     'global',   NULL)
ON CONFLICT (geo_code) DO NOTHING;

INSERT INTO dim_indicator (indicator_code, indicator_name, category, unit, frequency) VALUES
    ('CPI_COMBINED',   'Consumer Price Index — Combined',         'inflation',  'index',       'monthly'),
    ('CPI_RURAL',      'Consumer Price Index — Rural',            'inflation',  'index',       'monthly'),
    ('CPI_URBAN',      'Consumer Price Index — Urban',            'inflation',  'index',       'monthly'),
    ('WPI_OVERALL',    'Wholesale Price Index — Overall',         'inflation',  'index',       'monthly'),
    ('REPO_RATE',      'RBI Repo Rate',                           'monetary',   'percent',     'monthly'),
    ('REVERSE_REPO',   'RBI Reverse Repo Rate',                   'monetary',   'percent',     'monthly'),
    ('FOREX_RESERVES', 'Foreign Exchange Reserves',               'external',   'usd_billion', 'weekly'),
    ('CREDIT_GROWTH',  'Bank Credit Growth YoY',                  'banking',    'percent',     'monthly'),
    ('IIP_OVERALL',    'Index of Industrial Production — Overall','activity',   'index',       'monthly'),
    ('USD_INR',        'USD to INR Exchange Rate',                'external',   'inr',         'daily')
ON CONFLICT (indicator_code) DO NOTHING;