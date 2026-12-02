# Runbook: bulk loads

Some parcels do not arrive through scanners: the reference data set, and the parcels of a depot
that joins the network with its own history. A bulk load writes their history and state
straight into the table through pg-seeder:

```sh
tools/seed.py                                              # the reference data set (once)
tools/seed.py --route RT-200 --count 40 --prefix DEPOT7    # parcels for a route being onboarded
```

Bulk-loaded items carry `origin: bulk`. pg-projector does not project them one by one, and it
does not announce them: nobody wants forty "out for delivery" notices for parcels that were
loaded from a spreadsheet. The state becomes an ordinary one (`origin: stream`) with the
parcel's next scan.

Because the projector skips them, **a bulk load is not finished until the projections have been
rebuilt** (`rebuild.md`). The `seed` component does this for the reference data set.
