-- stg_forex.sql
-- Weekly forex reserves with WoW change and 4-week rolling average.

with raw as (
    select
        f.data_date,
        f.value                                      as reserves_usd_bn,
        lag(f.value) over (order by f.data_date)     as prev_week_value,
        lag(f.value, 52) over (order by f.data_date) as prev_year_value
    from fact_macro_series f
    join dim_indicator i
        on f.indicator_id = i.indicator_id
    where i.indicator_code = 'FOREX_RESERVES'
)

select
    data_date,
    reserves_usd_bn,
    -- Week-on-week change in USD billions
    round(reserves_usd_bn - prev_week_value, 3)      as wow_change_bn,
    -- YoY change %
    round(
        (reserves_usd_bn - prev_year_value)
        / nullif(prev_year_value, 0) * 100
    , 2)                                             as yoy_pct,
    -- 4-week rolling average (smooths weekly noise)
    round(avg(reserves_usd_bn) over (
        order by data_date
        rows between 3 preceding and current row
    ), 3)                                            as rolling_4w_avg_bn
from raw
order by data_date