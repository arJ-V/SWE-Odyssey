with source as (

    select * from {{ source('finance_close', 'net_revenue') }}

),

renamed as (

    select
        cast(month as date) as month,
        account_id,
        cast(net_revenue_usd as decimal(18, 2)) as net_revenue_usd,
        {{ dh_drop_meta(dt_column=none) }}
    from source

)

select * from renamed
