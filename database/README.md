# Database Directory

This directory stores SQL scripts, Row Level Security (RLS) verification queries, and schema notes for Supabase PostgreSQL.

## Phase 3 Schema & RLS Migrations

All 11 core tables (`profiles`, `user_roles`, `credit_wallets`, `credit_ledger`, `projects`, `generation_jobs`, `media_assets`, `project_clips`, `provider_configs`, `pricing_settings`, `system_settings`) with primary keys, foreign keys, indexes, check constraints, and Supabase Row Level Security policies live in:

- [0001_initial_schema_and_rls.py](../backend/alembic/versions/0001_initial_schema_and_rls.py)
- [0002_seed_default_settings.py](../backend/alembic/versions/0002_seed_default_settings.py)

### Apply Migrations

```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
```

### Verify Row Level Security in Supabase

1. Run [verify_rls.sql](verify_rls.sql) in the Supabase SQL Editor, or
2. Run the automated PostgreSQL RLS isolation test inside a rolled-back transaction:

```powershell
cd backend
$env:RUN_PG_RLS_TEST="1"
.\.venv\Scripts\python.exe -m pytest tests/test_rls_postgres.py
```
