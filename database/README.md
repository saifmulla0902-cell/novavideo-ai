# Database Directory

This directory stores SQL scripts, Row Level Security (RLS) policies, seed definitions, and verification checks for Supabase PostgreSQL.

## Timeline
- **Phase 1:** Directory initialized.
- **Phase 3:** Full PostgreSQL schema, foreign keys, indexes, constraints, and Row Level Security (`profiles`, `user_roles`, `credit_wallets`, `credit_ledger`, `generation_jobs`, `media_assets`, `projects`, `project_clips`, `provider_configs`, `pricing_settings`, `system_settings`) paired with Alembic migrations in `backend/alembic/`.
