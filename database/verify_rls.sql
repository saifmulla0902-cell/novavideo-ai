-- Run this script in Supabase SQL Editor (after alembic upgrade head) to verify Row Level Security isolation.
-- It uses ROLLBACK at the end so it leaves no test records behind.

BEGIN;

-- 1. Confirm RLS is enabled on all 11 tables
SELECT tablename, rowsecurity
FROM pg_tables
WHERE schemaname = 'public'
  AND tablename IN (
    'profiles', 'user_roles', 'credit_wallets', 'credit_ledger',
    'projects', 'generation_jobs', 'media_assets', 'project_clips',
    'provider_configs', 'pricing_settings', 'system_settings',
    'user_provider_tokens'
  )
ORDER BY tablename;

-- 2. Verify policies exist for authenticated user isolation
SELECT tablename, policyname, cmd, roles
FROM pg_policies
WHERE schemaname = 'public'
ORDER BY tablename, policyname;

-- 3. Simulate User A (replace UUIDs with real test user IDs from auth.users if testing live rows)
SET LOCAL ROLE authenticated;
SELECT set_config('request.jwt.claim.sub', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', true);
SELECT set_config('request.jwt.claim.role', 'authenticated', true);

-- User A must see 0 rows belonging to any other user (e.g. bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb)
SELECT count(*) AS user_b_profiles_visible_to_a
FROM profiles
WHERE id = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';

SELECT count(*) AS user_b_wallets_visible_to_a
FROM credit_wallets
WHERE user_id = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';

SELECT count(*) AS user_b_projects_visible_to_a
FROM projects
WHERE user_id = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb';

ROLLBACK;
