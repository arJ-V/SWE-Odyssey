with source as (

    select * from {{ source('finance_close', 'calendar') }}

),

renamed as (

    select
        cast(month as date) as month,
        cast(closed_on as date) as closed_on,
        {{ dh_drop_meta(dt_column=none) }}
    from source

)

select * from renamed
