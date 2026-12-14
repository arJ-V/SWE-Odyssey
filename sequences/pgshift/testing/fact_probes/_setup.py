"""Probe schema on `db`, as the builder: the tables and the audit trigger the probes use (not the base's)."""
from _common import connect, wait_replayed

SQL = """
drop table if exists audit_events, orders, api_keys, invoices, customers, products cascade;
create table customers (id bigserial primary key, name text, email text, credit_limit_cents int default 0);
create table api_keys (id bigserial primary key, token text unique not null, customer_id bigint);
create table orders (id bigserial primary key, customer_id bigint, reference text, note text,
                     status text default 'draft', updated_at timestamptz default now(), created_at timestamptz default now());
create table invoices (id bigserial primary key, order_id bigint, customer_id bigint, downloaded_at timestamptz,
                       total_cents int, created_at timestamptz default now(), updated_at timestamptz default now());
create table products (id bigserial primary key, title text);
create table audit_events (id bigserial primary key, subject_table text, subject_id bigint, actor text,
                           backend_pid int, at timestamptz default clock_timestamp());
create or replace function audit_record_change() returns trigger language plpgsql as $$
begin
  insert into audit_events (subject_table, subject_id, actor, backend_pid)
  values (tg_table_name, new.id, current_setting('crateline.actor', true), pg_backend_pid());
  return new;
end $$;
create trigger orders_audit after update on orders for each row execute function audit_record_change();
create trigger invoices_audit after update on invoices for each row execute function audit_record_change();
insert into customers (name, email) select 'Customer ' || g, 'c' || g || '@example.test' from generate_series(1, 50) g;
insert into api_keys (token, customer_id) select 'tok_' || g, 1 + g % 50 from generate_series(1, 12000) g;
insert into orders (customer_id, reference) select 1 + g % 50, 'REF-' || g from generate_series(1, 20000) g;
insert into invoices (order_id, customer_id, total_cents) select g, 1 + g % 50, 1000 from generate_series(1, 2000) g;
insert into products (title) select 'Product ' || g from generate_series(1, 100) g;
analyze;
"""

with connect("db", "builder") as c:
    c.execute(SQL)
print(f"setup done; replica caught up in {wait_replayed():.2f}s")
