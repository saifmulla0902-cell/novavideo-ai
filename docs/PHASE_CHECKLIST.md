# NovaVideo AI — Phase Checklist

> Rule: Items are marked `[x]` ONLY after real execution and testing.

## Phase 1: Inspect Repository, Create Structure, Initialize Frontend and Backend
- [x] Verify existing workspace/scratch path contains no conflicting NovaVideo files
- [x] Verify free-tier limits from official documentation and record in `docs/free_tier_limits.md`
- [x] Create directory structure: `frontend/`, `backend/`, `database/`, `docs/`
- [x] Initialize `frontend/` (React, Vite, TypeScript, Tailwind CSS v4, React Router, Lucide Icons, `.env.example`)
- [x] Initialize `backend/` (FastAPI, Pydantic Settings, SQLAlchemy, Alembic setup, pytest health test, `.env.example`)
- [x] Initialize `database/` and root `README.md` / `.gitignore`
- [x] Verify local backend health (`http://127.0.0.1:8000/api/v1/health`) and frontend (`http://localhost:5173`) + commit `259407b`

## Phase 2: Premium UI & Main Pages
- [x] Build Landing page (NovaVideo AI branding, Hero with "Create Stunning AI Videos & Images" + "Get Started", Feature showcase, How It Works, Daily Credits, FAQ, Footer)
- [x] Build responsive desktop sidebar and mobile slide-over drawer with all 11 navigation items
- [x] Build Dashboard, Video Studio, Image Studio, My Creations, My Projects, Generation History, Credits, Profile, Settings, Help Center, and Admin Panel pages
- [x] Mark unbuilt features visibly disabled with "Coming soon" and use empty states with zero fake data/credits/results
- [x] Move live backend health and readiness check to Settings page (`/app/settings`)
- [x] Verify Phase 2 UI and frontend build locally (confirmed by user)

## Phase 3: Supabase, Google OAuth, Database, Profiles, Wallets, RLS
- [x] Update `frontend/.env.example` (URL + publishable/anon key only) and `backend/.env.example` (DB URI, Supabase keys, storage bucket)
- [x] Create SQLAlchemy models and Alembic migrations (`0001_initial_schema_and_rls.py`, `0002_seed_default_settings.py`) for all 11 Section 8 tables with PKs, FKs, indexes, constraints, timestamps, and RLS policies
- [x] Implement backend Supabase JWT verification (`ES256`/`RS256` JWKS + `HS256`), `GET /api/v1/auth/me`, and `POST /api/v1/auth/sync` (first-login-only 20 video + 20 image wallets, returning login never resets)
- [x] Implement frontend Google OAuth (`@supabase/supabase-js` PKCE), `/login`, `/auth/callback`, logout, protected routes, profile picture display, and synced wallets
- [x] Add backend unit tests (`tests/test_auth.py`) and live PostgreSQL RLS verification (`tests/test_rls_postgres.py`, `database/verify_rls.sql`)
- [x] Verify Google Sign-In flow locally (confirmed by user)
- [ ] Run backend `pytest`, `tests/test_rls_postgres.py` (`RUN_PG_RLS_TEST=1`), and `frontend` `npm run build` locally (`pending`: run locally and share results)

## Phase 4: Credit Engine & App-Wide Daily Limit
- [ ] Pending Phase 3 verification and user approval

## Phase 5: Text-to-Image, Moderation, Cloud Storage, History, Downloads
- [ ] Pending

## Phase 6: Text-to-Video with Persistent Job Queue
- [ ] Pending

## Phase 7: Image Editing, Image-to-Video, Projects, Scene Builder
- [ ] Pending

## Phase 8: Admin Panel
- [ ] Pending

## Phase 9: Testing, Bug Fixes, Documentation
- [ ] Pending

## Phase 10: Free Deployment Instructions
- [ ] Pending
