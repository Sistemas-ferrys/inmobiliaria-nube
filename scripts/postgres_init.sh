#!/bin/sh
set -eu
# The app owns its database but does not need cluster superuser permissions.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v app_role="$POSTGRES_USER" <<'SQL'
ALTER ROLE :"app_role" NOSUPERUSER NOCREATEDB NOCREATEROLE;
SQL
