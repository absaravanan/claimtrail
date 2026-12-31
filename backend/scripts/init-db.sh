#!/bin/bash
set -euo pipefail

# This init hook runs on first database creation only. Some steps overlap with
# the official image defaults, but we keep them to preserve the existing setup.
psql \
    -v ON_ERROR_STOP=1 \
    --username "$POSTGRES_USER" \
    --dbname "postgres" \
    --set=app_user="$POSTGRES_USER" \
    --set=app_password="$POSTGRES_PASSWORD" \
    --set=app_db="$POSTGRES_DB" <<'SQL'
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_roles
        WHERE rolname = 'postgres'
    ) THEN
        CREATE ROLE postgres WITH LOGIN SUPERUSER PASSWORD 'postgres';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_roles
        WHERE rolname = :'app_user'
    ) THEN
        EXECUTE format(
            'CREATE ROLE %I WITH LOGIN SUPERUSER PASSWORD %L',
            :'app_user',
            :'app_password'
        );
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_database
        WHERE datname = :'app_db'
    ) THEN
        EXECUTE format('CREATE DATABASE %I', :'app_db');
    END IF;
END
$$;
SQL

psql \
    -v ON_ERROR_STOP=1 \
    --username "$POSTGRES_USER" \
    --dbname "$POSTGRES_DB" \
    --set=app_user="$POSTGRES_USER" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS public;

GRANT ALL ON SCHEMA public TO PUBLIC;

DO $$
BEGIN
    EXECUTE format(
        'GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO %I',
        :'app_user'
    );
    EXECUTE format(
        'GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO %I',
        :'app_user'
    );
END
$$;

GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO postgres;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO postgres;
SQL

echo "Database initialization completed successfully."