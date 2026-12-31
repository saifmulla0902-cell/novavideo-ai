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
- [x] Run live PostgreSQL RLS isolation test (`tests/test_rls_postgres.py` passed), `alembic upgrade head`, `npm run build`, and commit `dd92218`
- [x] Fix UTC datetime normalization in `schemas/common.py` so SQLite `test_returning_login_does_not_reset_wallets` matches UTC format

## Phase 4: Credit Engine & App-Wide Daily Limit
- [x] Implement backend-only pricing (`GET /api/v1/credits/pricing`), quote (`POST /api/v1/generations/quote`), balance (`GET /api/v1/credits/balance`), and history (`GET /api/v1/credits/history`)
- [x] Implement atomic credit reservation (`SELECT ... FOR UPDATE` + conditional SQL `UPDATE ... WHERE balance >= cost` + `Idempotency-Key`)
- [x] Implement exact non-duplicated refunds on failed jobs (`refund_failed_job` with `refund:{job_id}` idempotency)
- [x] Implement individual 24-hour reset anchored to signup time and app-wide daily limits from `system_settings`
- [x] Wire Dashboard and Credits pages to real balances, live reset countdown, app daily quota, backend quote tester, and credit transaction history
- [x] Write isolated DB tests (`tests/test_credits.py`) covering double click, parallel low balance, double refund, 24h reset, and app limit reached
- [x] Run backend `pytest -v` (`14 passed`, `1 skipped` live PG RLS test) and frontend `npm run build` (`3.08s`) locally
- [x] Start `uvicorn` and verify Dashboard & Credits UI (`balance`, `countdown`, `quote`, `history`) in browser (confirmed by user)

## Phase 5: Text-to-Image, Moderation, Cloud Storage, History, Downloads
- [x] Implement `ImageProvider` interface (`providers/base.py`) and `CloudflareImageProvider` (`providers/cloudflare.py`) with `@cf/black-forest-labs/flux-1-schnell` (`1:1`, `standard` 4 steps / `high_quality` 8 steps)
- [x] Keep `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` as empty placeholders in `backend/.env` & `backend/.env.example`, and document verified Cloudflare model limits in `docs/free_tier_limits.md`
- [x] Implement multilingual prompt detection (`en`, `hi`, `hi-Latn`, `mr`, `gu`, `bn`, `ta`, `te`, `kn`, `ml`, `pa`, `ur`, `ar`, `es`, `fr`, `de`, `ja`, `ko`, `zh`), Workers AI normalization (`@cf/meta/llama-3.1-8b-instruct-fast`), and safety moderation (`@cf/meta/llama-guard-3-8b` + deterministic rules)
- [x] Implement private Supabase Storage integration (`storage_service.py`), 50 MB per-user storage cap, signed previews/downloads, delete quota reclaim, and media reporting
- [x] Implement persistent image generation flow (`POST /api/v1/generations/image`, status polling, history, media endpoints, and startup interrupted-job recovery refunding once)
- [x] Make Image Studio (Text-to-Image only; Image-to-Image kept disabled Phase 7), My Creations, Generation History, Dashboard Recent Creations, and signed downloads live
- [x] Run final backend `pytest -v` (24 passed, 1 skipped) and frontend `npm run build`
- [x] Live Cloudflare Workers AI verification reported working by user (Phase 5 complete)

## Phase 6: Text-to-Video with Persistent Job Queue
- [x] Step 1: Create free Hugging Face Read access token and configure `HF_TOKEN` & `HF_VIDEO_SPACE` in `backend/.env`
- [x] Step 2: Verify live Wan-family ZeroGPU Space (`Upsampler/wan-2-2-14b-text-to-video`: `4s`, `480p`, `16:9`/`9:16`/`1:1`, ~39–40 GPU s/video, 300s/day HF free quota)
- [x] Step 3: Implement `HuggingFaceWanVideoProvider` (`gradio_client`), queue worker with concurrency=1, timeout/recovery, safety check, app-wide 5/day limit, MP4 storage, README third-party notice, and Video Studio UI
- [x] Run isolated failure/refund/concurrency tests (`tests/test_video_generation.py` — 31 passed, 1 skipped) and verify 1 real Text-to-Video generation end-to-end (confirmed by user)
- [x] Add live animated `GenerationProgressPanel` with elapsed timer & honest indeterminate shimmer bar (no fake percentages)
- [x] Record actual measured video generation time in `docs/free_tier_limits.md` (`62.68s` / `62,676 ms`, `334,949 bytes`, `832x480`)
- [x] Run final `npm run build` (`2.93s`) & `pytest -v` (`31 passed, 1 skipped`) after progress animation update before committing Phase 6

## Phase 7: Image Editing, Image-to-Video, Projects, Scene Builder
- [x] Part 1 (My Projects): Backend CRUD + clip timeline API (`backend/app/api/v1/projects.py`, `backend/app/services/project_service.py`, `backend/app/schemas/projects.py`) with non-destructive project & clip delete (saved media & storage stay intact) and constraint-safe clip reordering/compaction
- [x] Part 1 (My Projects): Frontend `My Projects` workspace (`MyProjectsPage.tsx`), sequential storyboard preview player, `My Creations` "Add to project" modal, Dashboard real project summary, and Studio target project dropdowns
- [x] Part 1 (My Projects): Isolated tests (`backend/tests/test_projects.py`) + live user verification using existing saved images/videos (zero AI calls)
- [x] Postponed items marked visibly disabled `"Coming soon"`: Image-to-Image editing (`ImageStudioPage.tsx`), Image-to-Video (`VideoStudioPage.tsx`), and Clip Trim (`MyProjectsPage.tsx`)

## Phase 8: Admin Panel
- [x] Backend admin endpoints (`backend/app/api/v1/admin.py`, `admin_service.py`, `schemas/admin.py`) protected strictly by `Depends(require_admin)`: overview stats, provider status, storage usage, searchable user list (name, email, joined date, last login — zero passwords), filterable job list, manual job refund, audited credit adjustment (`credit_ledger` `admin_adjustment`), pricing rules, and system daily/neuron/storage limits
- [x] Database-only admin promotion instructions documented in `README.md` (zero public promote endpoints)
- [x] Frontend `AdminPanelPage.tsx` + role-gated `<AdminRoute />` + hidden sidebar navigation for non-admin users (`AppLayout.tsx`)
- [x] Isolated tests in `backend/tests/test_admin.py` + `last_login_at` update test in `test_auth.py`

## Pre-Phase 9 Feature 1: Image-to-Image Editing (`@cf/black-forest-labs/flux-2-klein-4b`, 5 credits)
- [x] Verify FLUX.2 klein 4B multipart input support (<512×512), fixed 4-step config, and neuron costs in `docs/free_tier_limits.md`
- [x] Upload validation & Pillow normalization (`<= 10 MB`, PNG/JPEG/WebP, EXIF strip, scaled `< 512×512`) + required rights/no-misleading-real-people confirmation
- [x] Fail-closed image vision safety check (`@cf/meta/llama-3.2-11b-vision-instruct`) + text moderation (`@cf/meta/llama-guard-3-8b`) + anti-misleading real-person safeguards before credit deduction (`0` credits on error/unavailability/unsafe)
- [x] App-wide daily Cloudflare neuron counter & limit (`daily_cf_neuron_limit` in `system_settings`) counting safety checks, translation, and image generations/edits
- [x] Frontend `Image-to-Image Editing` tab unlocked in `ImageStudioPage.tsx` (`Image-to-Video` & `Clip Trim` remain `Coming soon`)
- [x] Isolated tests in `backend/tests/test_image_editing.py` (`0` real AI calls)
- [x] Install new requirements (`Pillow`, `python-multipart`), accept Meta Llama 3.2 Vision one-time license (`agree`), run `pytest -v` (`41 passed, 1 skipped`) + `npm run build` (`6.31s`), and verify real Image-to-Image edit live (confirmed by user)

## Pre-Phase 9 Feature 2: Image-to-Video (`zerogpu-aoti/wan2-2-fp8da-aoti-faster`, 10 credits)
- [x] Research live Wan I2V ZeroGPU Space (`zerogpu-aoti/wan2-2-fp8da-aoti-faster`: `4s @ 480p`, 16 fps, `832×480` / `480×832` / `640×640`, 60s ZeroGPU reservation at 4 steps) and obtain user approval before coding
- [x] Add `HF_I2V_SPACE` config setting & `.env.example` placeholder, plus shared `_HuggingFaceZeroGPUBase` & `HuggingFaceWanI2VProvider` with dynamic `/generate_video` schema inspection (supports optional `end_image`)
- [x] Implement upload validation (`PNG/JPEG/WebP`, `<= 10 MB`, EXIF strip), required rights/real-person confirmation, fail-closed vision + prompt + negative-prompt safety checks (counting CF neurons before charging credits), shared `_VIDEO_PROVIDER_LOCK`, and `daily_hf_gpu_seconds_limit` (`system_settings`)
- [x] Unlock `Image-to-Video` tab in `VideoStudioPage.tsx` and expose `daily_hf_gpu_seconds_limit` in `AdminPanelPage.tsx`
- [x] Run isolated backend test suite (`tests/test_video_i2v.py`, `pytest -v`) and frontend production build (`npm run build`) (confirmed by user)
- [x] Verify 1 real Image-to-Video generation end-to-end and get user approval before Feature 3 (`6s` & `8s` videos) (confirmed by user)

## Pre-Phase 9 Feature 3: Extended `6s` & `8s` Videos (`480p`: `6s = 15 credits`, `8s = 20 credits`)
- [x] Research free running ZeroGPU Spaces (`Wan 2.2` caps at `5s`, `SkyReels-V2`/`LTX` risks) and propose two-clip chaining (`Clip 1 -> last frame -> Clip 2 -> ffmpeg join`), GPU seconds, quality risks, and Render Free `512 MB` RAM support (approved by user)
- [x] Add `ffmpeg` media helper (`backend/app/services/video_concat_service.py` using system `ffmpeg` on Render Debian 12 + `imageio-ffmpeg` fallback, low-RAM `-c copy` concat & last-frame PNG extraction) and add `imageio-ffmpeg` to `backend/requirements.txt`
- [x] Update provider sub-clip support (`3s`/`4s`), GPU seconds estimates (`~100s` chained T2V, `~120s` chained I2V), shared `_VIDEO_PROVIDER_LOCK` worker, mid-chain single full refund + Clip 1 GPU accounting, and `VideoStudioPage.tsx` `6s`/`8s` UI
- [x] Write isolated tests in `backend/tests/test_video_extended.py` (`0` real AI/HF calls)
- [ ] Install updated `requirements.txt` (`imageio-ffmpeg`), run `pytest -v`, and run `npm run build`
- [ ] Verify 1 real `6s` (or `8s`) chained video generation end-to-end and get user approval before Phase 9

## Post-Phase 8 Fix 1: Image Aspect Ratios (`1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`)
- [x] Verify official Cloudflare Workers AI parameter & pricing docs (`flux-1-schnell` `1:1` only vs `flux-2-klein-4b` `multipart/form-data` `width`/`height` at `104.20 Neurons/MP`, `~105 Neurons` T2I / `~126–131 Neurons` editing) and get user approval
- [x] Expand `FLUX2_KLEIN_DIMENSIONS` and capabilities to all 7 ratios (`1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`) across Text-to-Image and Image Editing, routing non-`1:1` T2I via `flux-2-klein-4b` (`5 credits`) and enforcing `standard` quality cleanly
- [x] Update `QuoteRequest`, neuron accounting (`text_to_image_klein: 105`, `image_to_image_edit_square: 131`), and `ImageStudioPage.tsx` aspect-ratio controls, quality auto-lock, and dynamic neuron guidance
- [x] User confirmed Image Studio 7 ratios work and full `pytest -v` (`59 passed, 1 skipped`) + `npm run build` (`2.80s`) passed

## Post-Phase 8 Fix 2: Video Prompt Following, Motion Enhancer & Model Settings
- [x] Diagnose prompt distortion (`llama-3.1-8b-instruct-fast` Hinglish mistranslation + meta-phrase leaks, missing casual Hinglish vocabulary, `guidance_scale=1 / guidance_scale_2=1` disabling negative prompt & CFG, and hidden original prompt in Video Studio)
- [x] Upgrade `prompt_service.py` Hinglish detection (`STRONG_HINGLISH_WORDS` + connector-vocab pair detection), action & camera-preserving video translation, meta-wrapper stripping, and add optional `POST /api/v1/prompts/enhance` endpoint (`prompt_enhance: 10 Neurons`) with safety check before & after enhancement
- [x] Expose Space-clamped `steps` (`4`/`6`/`8`, default `4`) & `guidance_scale` / `guidance_scale_2` (`Balanced 1.0 / 2.0 T2V, 1.0 / 3.0 I2V`, `Raw 1.0 / 1.0`, `Strict 1.5 / 3.5`), scale `QuoteRequest` ZeroGPU estimates cleanly, and display Original Prompt + Normalized Prompt Sent + Model Settings on Video Studio & History
- [x] Write isolated tests (`0` real AI/HF calls) in `backend/tests/test_video_generation.py`
- [x] Run isolated `pytest -v` (`59 passed, 1 skipped`) and `npm run build` (`2.80s`), and verify Hinglish prompt + Enhancer live in Video Studio (confirmed by user)

## Post-Phase 8 Fix 3: Native Audio (`Lightricks/LTX-2-3`), `720p`, `1024p (Upscaled)`, & Video Ratios
- [x] Research live ZeroGPU audio/HD Spaces (`Lightricks/LTX-2-3`, `hkchengrex/MMAudio`) and Wan 2.2 ratios (`4:3`, `3:4`), verify APIs, quotas, and obtain user approval (Option A, no MMAudio/separate upscaler)
- [x] Add `HF_LTX_VIDEO_SPACE` in `config.py`, `backend/.env.example`, `backend/.env`, unlock `4:3` & `3:4` on `HuggingFaceWanVideoProvider`, and implement `HuggingFaceLTXVideoProvider` (`T2V` + `I2V`, `4s` @ `24 fps` native audio, `/64` grid `512p` / `720p` / `1024p_upscaled` for `1:1`/`3:2`/`2:3` only)
- [x] Update pricing (`video_4s_512p_audio=15`, `video_4s_720p_audio=20`, `video_4s_1024p_upscaled_audio=20`), Alembic migration `0003_seed_ltx_video_pricing.py`, shared `daily_hf_gpu_seconds_limit` across Wan + LTX, and `README.md` LTX-2 Community License notice
- [x] Update `VideoStudioPage.tsx` (Wan 2.2 Silent vs LTX-2.3 Audio selector, hide `"1024p (Upscaled)"` for incompatible ratios, I2V aspect snapping/selector), `GenerationHistoryPage.tsx`, and `CreditsPage.tsx`
- [x] Run isolated tests (`backend/tests/test_video_ltx.py`, `59 passed, 1 skipped` total) and `npm run build` (`2.80s`), and verify 1 real `720p` LTX-2.3 audio video generation live (confirmed by user)

## Phase 9: Testing, Bug Fixes, Documentation
- [x] Audit & harden backend routes: add per-user burst rate limiting (`backend/app/core/rate_limit.py`) on generation, prompt, and sync routes alongside daily/neuron/ZeroGPU quotas
- [x] Fix frontend stale phase badges & disabled actions (`LandingPage.tsx`, `SettingsPage.tsx`, `HelpCenterPage.tsx`) and mobile layout overflow/modal scrolling (`VideoStudioPage.tsx`, `ImageStudioPage.tsx`, `MyCreationsPage.tsx`)
- [x] Expand isolated audit test suite (`backend/tests/test_phase9_audit.py`: all 7 T2I & 7 Image Edit ratios, cross-user ownership isolation, history filters, signed PNG/MP4 downloads, delete quota reclaim, upload validation, moderation, LTX Space down/quota/timeout refund, burst 429 rate limits, and source secret scan; `0` real AI calls)
- [x] Rewrite root `README.md` with complete features, Mermaid architecture diagram, tech stack, setup, free-tier limits, known limitations, model licenses, and placeholders for screenshots, live link, and demo video
- [x] Run final full isolated `pytest -v` (`66 passed` incl. live PostgreSQL RLS) & `npm run build` (`✓ built in 2.81s`), and confirm zero `.env` files tracked via `git ls-files "*env*"`
- [x] Verify git commit history secret scan (`0` `.env` files and `0` real token/DB-password matches across all commits via `git log --all`)
- [x] Commit Phase 9 locally (`7afd2c4`) and obtain user approval for Phase 10 (`live mobile 375px` remains optional/user-side check)

## Phase 10: Free Deployment Instructions
- [x] Step 1 — Pre-deploy verification on `HEAD`: clean git status, `git ls-files "*env*"` (`0` `.env`), history secret scan (`0` matches), `66 passed` (`pytest -v` incl. live Postgres RLS), `npm run build` (`2.73s`)
- [x] Step 2 — GitHub repository created & pushed (`saifmulla0902-cell/novavideo-ai`, `main` tracking, `.env` excluded)
- [x] Step 3 — Backend deployed on Render Free (`https://novavideo-ai-tivc.onrender.com`): `render.yaml`, `.python-version` (`3.13.5`), `ffmpeg` verified (`/usr/bin/ffmpeg` + `imageio-ffmpeg`), `alembic upgrade head` in start command, `--workers 1`, bounded rate limiter, `512 MB` RAM / sleep recovery audit, `/api/v1/health` (`ok`, `production`) & `/api/v1/system/readiness` (all `True`)
- [x] Step 4 — Frontend deployed on Vercel Hobby (`frontend/vercel.json` SPA rewrite, `Root Directory: frontend`, public `VITE_*` vars only)
- [x] Step 5 — Connected live origin & auth: Vercel `VITE_API_BASE_URL`, Render `FRONTEND_ORIGINS` (`https://novavideo-ai-orpin.vercel.app`), Supabase `Site URL` + `/auth/callback`
- [x] Step 6 — Google Auth Platform moved from `Testing` to `In production` (`Branding` configured & published)
- [x] Step 7 — Live site checklist completed / confirmed by user (`done`)
- [ ] Step 8 — Update `README.md` with live links, limits, and known limitations, run final check (`test_phase9_no_hardcoded_secrets_in_repository_code` + `.env` guard), commit, and push to `origin main`
