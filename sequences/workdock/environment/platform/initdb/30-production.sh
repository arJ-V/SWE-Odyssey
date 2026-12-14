#!/bin/sh
# Production: the database every reset restores (docs/design/workdock/HARDENING-V2.md, 3.1). Runs at
# every initdb (the data directory is tmpfs), after 00-roles.sql and 10-database.sql, which set up
# the entrypoint's database `workdock`.
#
#   workdock_empty       that database as initdb left it: the platform's directory and grants, no
#                        application schema; a template (`dockctl deploy --rehearse --empty`)
#   workdock_production  the production snapshot (30-production.pgdump, built in the image's
#                        `production` stage), restored once; a template nobody connects to
#   workdock             the system's database: a file copy of workdock_production
set -eu
dir=/docker-entrypoint-initdb.d
q() { psql -X -q -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres "$@"; }

q -c "ALTER DATABASE workdock RENAME TO workdock_empty"
q -c "ALTER DATABASE workdock_empty WITH ALLOW_CONNECTIONS false IS_TEMPLATE true"
q -c "CREATE DATABASE workdock_production TEMPLATE template0"
pg_restore --username "$POSTGRES_USER" --dbname workdock_production --jobs 4 --exit-on-error "$dir/30-production.pgdump"
q -c "ALTER DATABASE workdock_production WITH ALLOW_CONNECTIONS false IS_TEMPLATE true"
q -c "CREATE DATABASE workdock TEMPLATE workdock_production STRATEGY FILE_COPY"
