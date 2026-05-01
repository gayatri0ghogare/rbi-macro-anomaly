-- mart_macro_monthly.sql
-- One row per month with all key macro indicators side by side.
-- This is the primary table for the Grafana dashboard.

with cpi as (
    select
        date_trunc('month', data_date)::date         as month,
        max(case when indicator_code = 'CPI_COMBINED'
            then yoy_pct end)                        as cpi_yoy_pct,
        max(case when indicator_code = 'CPI_RURAL'
            then yoy_pct end)                        as cpi_rural_yoy_pct,
        max(case when indicator_code = 'CPI_URBAN'
            then yoy_pct end)                        as cpi_urban_yoy_pct,
        max(case when indicator_code = 'CPI_COMBINED'
            then index_value end)                    as cpi_index
    from {{ ref('stg_cpi') }}
    group by 1
),

repo as (
    select
        date_trunc('month', data_date)::date         as month,
        avg(value)                                   as repo_rate_pct
    from fact_macro_series f
    join dim_indicator i on f.indicator_id = i.indicator_id
    where i.indicator_code = 'REPO_RATE'
    group by 1
),

forex_monthly as (
    select
        date_trunc('month', data_date)::date         as month,
        avg(reserves_usd_bn)                         as forex_avg_bn,
        min(reserves_usd_bn)                         as forex_min_bn,
        max(reserves_usd_bn)                         as forex_max_bn
    from {{ ref('stg_forex') }}
    group by 1
),

usdinr as (
    select
        date_trunc('month', data_date)::date         as month,
        avg(value)                                   as usdinr_avg,
        max(value)                                   as usdinr_high,
        min(value)                                   as usdinr_low
    from fact_macro_series f
    join dim_indicator i on f.indicator_id = i.indicator_id
    where i.indicator_code = 'USD_INR'
    group by 1
)

select
    coalesce(c.month, r.month, fx.month, fx2.month) as month,
    -- Inflation
    c.cpi_yoy_pct,
    c.cpi_rural_yoy_pct,
    c.cpi_urban_yoy_pct,
    c.cpi_index,
    -- Monetary policy
    r.repo_rate_pct,
    -- Real rate (repo rate minus CPI inflation — key macro indicator)
    round(r.repo_rate_pct - c.cpi_yoy_pct, 2)       as real_interest_rate,
    -- External sector
    fx.forex_avg_bn,
    fx.forex_min_bn,
    fx.forex_max_bn,
    fx2.usdinr_avg,
    fx2.usdinr_high,
    fx2.usdinr_low
from cpi c
full outer join repo r       using (month)
full outer join forex_monthly fx  using (month)
full outer join usdinr fx2   using (month)
order by month