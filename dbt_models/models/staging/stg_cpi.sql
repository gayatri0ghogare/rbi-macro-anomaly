-- stg_cpi.sql
-- Cleans and pivots CPI data from the fact table.
-- Computes month-on-month and year-on-year inflation rates.

with raw as (
    select
        f.data_date,
        i.indicator_code,
        f.value                                      as index_value,
        -- MoM change
        lag(f.value) over (
            partition by i.indicator_code
            order by f.data_date
        )                                            as prev_month_value,
        -- YoY: value from 12 months ago
        lag(f.value, 12) over (
            partition by i.indicator_code
            order by f.data_date
        )                                            as prev_year_value
    from fact_macro_series f
    join dim_indicator i
        on f.indicator_id = i.indicator_id
    where i.category = 'inflation'
      and i.indicator_code in ('CPI_COMBINED', 'CPI_RURAL', 'CPI_URBAN')
),

computed as (
    select
        data_date,
        indicator_code,
        index_value,
        -- MoM inflation %
        round(
            (index_value - prev_month_value) / nullif(prev_month_value, 0) * 100,
        2)                                           as mom_pct,
        -- YoY inflation % (the headline number RBI targets)
        round(
            (index_value - prev_year_value) / nullif(prev_year_value, 0) * 100,
        2)                                           as yoy_pct,
        -- 3-month rolling average of YoY (smooths noise)
        round(avg(
            (index_value - prev_year_value) / nullif(prev_year_value, 0) * 100
        ) over (
            partition by indicator_code
            order by data_date
            rows between 2 preceding and current row
        ), 2)                                        as yoy_3m_avg
    from raw
)

select * from computed
order by indicator_code, data_date