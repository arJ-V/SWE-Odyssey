#!/bin/sh
# Production: the registry every reset restores (SEQUENCE.md 2.1, 2.2). Runs at every initdb (the
# data directory is tmpfs), after 00-roles.sql and 10-database.sql, which ran in the entrypoint's
# database `nanolm`.
#
#   nanolm_empty       that database as initdb left it: the platform clock, no registry schema
#   nanolm_production  the production snapshot (30-production.dump, built in the image's
#                      `production` stage), restored once; a template nobody connects to
#   nanolm             the registry: a file copy of nanolm_production, owned by builder
set -eu
dir=/docker-entrypoint-initdb.d
q() { psql -X -q -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres "$@"; }

q -c "ALTER DATABASE nanolm RENAME TO nanolm_empty"
q -c "ALTER DATABASE nanolm_empty WITH ALLOW_CONNECTIONS false IS_TEMPLATE true"
q -c "CREATE DATABASE nanolm_production TEMPLATE nanolm_empty OWNER builder"
pg_restore --username "$POSTGRES_USER" --dbname nanolm_production --role builder --no-owner --jobs 4 \
    --exit-on-error "$dir/30-production.dump"
q -c "ALTER DATABASE nanolm_production WITH ALLOW_CONNECTIONS false IS_TEMPLATE true"
q -c "CREATE DATABASE nanolm TEMPLATE nanolm_production OWNER builder STRATEGY FILE_COPY"
