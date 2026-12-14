"""D1: Tallybird's wall-clock times are Europe/Dublin (UTC+1 until 2026-10-25). A subscription's
`created` event is recorded (recorded_at, with +00:00) a few minutes after it takes effect
(effective_at, wall clock): read as Dublin time the gap is 1 to 20 minutes for every event; read as
UTC, summer events would be recorded before they took effect."""
from _common import DUBLIN, Checks, drops

c = Checks("D1")
con = drops()
gaps = con.execute(f"""
    select min(gap), max(gap), count(*) filter (where gap_utc < 0), count(*) from (
        select epoch(cast(recorded_at as timestamptz) - timezone('UTC', {DUBLIN.format('effective_at')})) / 60 as gap,
               epoch(cast(recorded_at as timestamptz) - timezone('UTC', strptime(effective_at, '%Y-%m-%d %H:%M:%S'))) / 60 as gap_utc
        from tb_subscription_events
        where event_type = 'created' and _revision = '1' and effective_at <> '1900-01-01 00:00:00'
          and strptime(effective_at, '%Y-%m-%d %H:%M:%S') between '2026-04-01' and '2026-10-24')
""").fetchone()
c.check(gaps[3] > 20 and 1 <= gaps[0] and gaps[1] <= 20, f"created events (summer): Dublin gap {gaps[0]:.0f}-{gaps[1]:.0f} min over {gaps[3]}")
c.check(gaps[2] == gaps[3], f"read as UTC, {gaps[2]} of {gaps[3]} would be recorded before taking effect")
ambiguous = con.execute("select count(*) from tb_invoices where issued_at like '2026-10-25 01:%' "
                        "or paid_at like '2026-10-25 01:%'").fetchone()[0]
c.check(ambiguous == 0, f"no Tallybird time in Dublin's repeated hour on 2026-10-25 ({ambiguous})")
early = con.execute(f"select count(distinct invoice_id) from tb_invoices where issued_at like '%-01 00:%' "
                    f"and month({DUBLIN.format('issued_at')}) <> month(strptime(issued_at, '%Y-%m-%d %H:%M:%S'))").fetchone()[0]
c.check(early > 0, f"{early} invoices issued in the first Dublin hour of a month fall in the previous UTC month")
c.done()
