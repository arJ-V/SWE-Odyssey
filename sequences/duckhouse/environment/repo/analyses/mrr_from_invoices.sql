-- MRR as finance first asked for it, from invoices: subscription lines by the month they were issued.
-- Superseded by nothing yet; kept for reference.
select
    date_trunc('month', strptime(i.issued_at, '%Y-%m-%d %H:%M:%S'))::date as month,
    i.customer_ref,
    l.plan_code,
    sum(cast(l.amount_minor as bigint)) / 100.0 as mrr
from {{ source('tallybird_legacy', 'invoice_lines') }} as l
join {{ source('tallybird_legacy', 'invoices') }} as i on i.invoice_id = l.invoice_id
where l.kind = 'subscription'
  and strptime(i.issued_at, '%Y-%m-%d %H:%M:%S') >= date_trunc('month', current_date) - interval 6 month
group by all
order by 1, 2
