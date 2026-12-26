#!/bin/bash
# Postgres runs this once, when the data folder is still empty.
# Every app gets its own database and user, and can't open the others.
set -euo pipefail

create_app_db() {
  local name="$1" password="$2"
  psql -v ON_ERROR_STOP=1 -U postgres -v name="$name" -v password="$password" <<'SQL'
CREATE ROLE :"name" LOGIN PASSWORD :'password';
CREATE DATABASE :"name" OWNER :"name";
REVOKE CONNECT ON DATABASE :"name" FROM PUBLIC;
SQL
}

create_app_db demo "$DEMO_PASSWORD"
create_app_db agentops "$AGENTOPS_PASSWORD"
