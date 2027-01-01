# NovaVideo AI

> Zero-cost, full-stack AI Video & Image Generation SaaS platform (portfolio & engineering showcase) built on verified free-tier infrastructure: React + Vite + TypeScript + Tailwind CSS on Vercel Hobby, FastAPI + SQLAlchemy + Alembic on Render Free, Supabase (PostgreSQL with Row Level Security, Google OAuth Auth, Private Storage), Cloudflare Workers AI (Image generation, Image editing, multilingual normalization & moderation), and Hugging Face ZeroGPU Spaces (Wan 2.2 + Lightricks LTX-2.3 with native audio).

- **Live App URL (Vercel Hobby):** [https://novavideo-ai-orpin.vercel.app](https://novavideo-ai-orpin.vercel.app)
- **Live Backend API (Render Free):** [https://novavideo-ai-tivc.onrender.com](https://novavideo-ai-tivc.onrender.com) ([Health](https://novavideo-ai-tivc.onrender.com/api/v1/health) · [Readiness](https://novavideo-ai-tivc.onrender.com/api/v1/system/readiness))
- **Demo Video Link:** `[Add recorded walkthrough video URL here]`

See [docs/PHASE_CHECKLIST.md](docs/PHASE_CHECKLIST.md) for verified milestone status and [docs/free_tier_limits.md](docs/free_tier_limits.md) for exact free-tier quotas and observed benchmarks.

> **Third-Party AI Data Notice:** Prompts and uploaded reference images submitted for image generation, image editing, or video generation are sent from the FastAPI backend to external free-tier AI inference providers — **Cloudflare Workers AI** (`@cf/black-forest-labs/flux-1-schnell`, `@cf/black-forest-labs/flux-2-klein-4b`, `@cf/meta/llama-3.2-11b-vision-instruct`, `@cf/meta/llama-3.1-8b-instruct-fast`, `@cf/meta/llama-guard-3-8b`) and configured **Hugging Face ZeroGPU Spaces** (`Upsampler/wan-2-2-14b-text-to-video`, `zerogpu-aoti/wan2-2-fp8da-aoti-faster`, `Upsampler/ltx-video`). Do not upload confidential, private, or misleading likeness content. Completed outputs save privately to Supabase Storage (`novavideo-private`) and load only via short-lived signed URLs.

---

## Features

- **Google OAuth & PostgreSQL RLS Isolation:** Supabase Auth PKCE flow (`ES256`/`RS256` JWKS + `HS256` verification), `last_login_at` audit tracking, zero passwords collected/stored, and PostgreSQL Row Level Security across all 11 tables.
- **Atomic Credit Engine & 24h Individual Reset:**
  - Separate **Video** (`20/day`) and **Image** (`20/day`) wallets anchored to each user's signup timestamp (logging out never resets early).
  - Backend-only pricing catalog, row-locked atomic reservations (`SELECT ... FOR UPDATE` + conditional `UPDATE` + `Idempotency-Key`), and guaranteed single automatic refunds on failure, cancellation, or worker timeout.
- **Image Studio (`Text-to-Image` & `Image-to-Image Editing`):**
  - **Text-to-Image:** All 7 aspect ratios (`1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`) — `1:1` via `@cf/black-forest-labs/flux-1-schnell` (`standard` 4 steps / `5 cr`, `high_quality` 8 steps / `10 cr`) and non-square ratios via `@cf/black-forest-labs/flux-2-klein-4b` (`5 cr`).
  - **Image Editing:** Edit uploaded PNG/JPEG/WebP images (`<= 10 MB`, EXIF-stripped, scaled `< 512px`) in all 7 ratios via `FLUX.2 klein 4B` (`5 cr`) with required rights confirmation.
- **Video Studio (`Text-to-Video` & `Image-to-Video`, Multi-Engine):**
  - **Wan 2.2 Silent (`Upsampler/wan-2-2-14b-text-to-video` & `zerogpu-aoti/wan2-2-fp8da-aoti-faster`):** `3s` (`8 cr`), `4s` (`10 cr`), `6s` (`15 cr`), and `8s` (`20 cr`) at `480p`; T2V supports 5 aspect ratios (`16:9`, `9:16`, `1:1`, `4:3`, `3:4`); defaults `CFG 1.0 / 1.0` to avoid the Space's `2.2×` GPU pass multiplier (`~31–39s` GPU, **`7–9` Wan clips/day**); `6s`/`8s` extend clip 1's exact last frame via `ffmpeg` stream concat; configurable `steps` (`4`/`6`/`8`) + `CFG` presets + negative prompt.
  - **Lightricks LTX-2.3 (`Upsampler/ltx-video`, T2V + I2V with Native Audio):** `2s` / `3s` / `4s` @ `24 fps` synchronized audio with dynamic ZeroGPU reservation (`20s` min floor, **`~7–13+` clips/day** on `512p` `2s–4s`) in `480p/512p` (`8 / 12 / 15 cr`, 7 ratios), native `720p` (`12 / 16 / 20 cr`, 7 ratios), and `1024p (Upscaled)` (`14 / 18 / 20 cr`, `1:1`, `3:2`, `2:3` only).
  - **Persistent Sequential Queue:** Shared `_VIDEO_PROVIDER_LOCK` (`concurrency=1`), real milestone tracking + elapsed progress animation, cancel-while-queued, and startup recovery of interrupted jobs.
  - **Optional Personal Hugging Face Token (BYOK):** Users can optionally save or delete their own encrypted Hugging Face Read token in **Settings** (`BYOK_ENCRYPTION_KEY` Fernet encryption at rest; never returned to the browser or logged; skips the app-wide ZeroGPU pool while charging normal user credits and failing with single refunds without falling back to the app token).
- **Multilingual Prompt Pipeline, Moderation & Burst Rate Limits:**
  - Supports **19+ languages** (including English, Hindi, and Hinglish) with action- and camera-preserving translation (`llama-3.1-8b-instruct-fast`), optional **Enhance Motion Prompt** preview (`POST /api/v1/prompts/enhance`), deterministic + Llama Guard (`llama-guard-3-8b`) + fail-closed vision safety & anti-deepfake real-person protection (`llama-3.2-11b-vision-instruct`).
  - Shared daily caps (`daily_image_generation_limit`, `daily_video_generation_limit`, `daily_cf_neuron_limit`, `daily_hf_gpu_seconds_limit`) plus per-user sliding-window HTTP burst rate limits (`429 Retry-After`).
- **My Creations, My Projects & Generation History:**
  - Private bucket playback, signed PNG/MP4 downloads, storage cap tracking (`50 MB/user`, reclaimed cleanly on delete), media reporting, filterable history with original + normalized prompt audit trail, and non-destructive project workspaces with clip reordering and sequential storyboard playback (`Clip Trim` marked *Coming soon*).
- **Role-Gated Admin Panel:** DB-only `user_roles` promotion (zero public promote endpoints); overview metrics, provider telemetry, searchable users (email, name, joined, last login), filterable job monitor, manual refund trigger, audited `credit_ledger` adjustments, and live pricing/limit configuration.

---

## Architecture Diagram

```mermaid
flowchart LR
    U["User Browser (Desktop & Mobile)"] -->|"SPA + Google OAuth PKCE"| FE["React + Vite + TypeScript Frontend\n(Vercel Hobby)"]
    FE <-->|"Google OAuth Login / JWT"| AUTH["Supabase Auth"]
    FE -->|"REST API + Bearer JWT + Idempotency-Key"| API["FastAPI Backend + Rate Limiter + Worker\n(Render Free · 512 MB RAM)"]
    API <-->|"SQLAlchemy / Alembic + Row Locks & RLS"| DB[("Supabase PostgreSQL\n11 Tables + RLS Policies")]
    API <-->|"Private Upload + Signed URLs (50 MB/user)"| ST[("Supabase Private Storage\nnovavideo-private")]
    API -->|"FLUX.1 schnell · FLUX.2 klein · Llama Guard · Vision"| CF["Cloudflare Workers AI\n(10,000 Neurons/day Free)"]
    API -->|"gradio_client · Sequential Queue (lock=1)"| HF["Hugging Face ZeroGPU Spaces\nWan 2.2 + LTX-2.3 Audio (300s/day Free)"]
```

---

## Tech Stack

| Layer | Technologies | Hosting / Tier |
| :--- | :--- | :--- |
| **Frontend** | React 19, Vite 8, TypeScript, Tailwind CSS v4, React Router, Lucide Icons, `@supabase/supabase-js` | Vercel Hobby (`$0/mo`, non-commercial portfolio) |
| **Backend API & Worker** | Python, FastAPI, Pydantic v2 / Pydantic Settings, SQLAlchemy 2, Alembic, `psycopg[binary]` | Render Free Web Service (`$0/mo`, 512 MB RAM) |
| **Auth, Database & Storage** | Supabase Auth (Google OAuth, `ES256`/`RS256`/`HS256`), PostgreSQL 15+ (RLS), Private Storage Buckets | Supabase Free Plan (`$0/mo`, 500 MB DB, 1 GB Storage) |
| **Image AI & Moderation** | `@cf/black-forest-labs/flux-1-schnell`, `flux-2-klein-4b`, `llama-3.1-8b-instruct-fast`, `llama-guard-3-8b`, `llama-3.2-11b-vision-instruct` | Cloudflare Workers AI (`$0/mo`, 10,000 Neurons/day) |
| **Video AI & Media Tools** | `gradio_client`, `Upsampler/wan-2-2-14b-text-to-video`, `zerogpu-aoti/wan2-2-fp8da-aoti-faster`, `Upsampler/ltx-video`, `Pillow`, `imageio-ffmpeg` / `ffmpeg` | Hugging Face ZeroGPU (`$0/mo`, 300 GPU sec/day) |

---

## Repository Structure

```text
novavideo-ai/
├── backend/              # FastAPI app, Alembic migrations, providers, services, isolated pytest suite
│   └── .python-version   # Pinned Python 3.13.5 runtime for Render
├── frontend/             # React + Vite + TypeScript SPA (12 routes + responsive sidebar/mobile drawer)
│   └── vercel.json       # React Router SPA rewrite ("/(.*)" -> "/index.html")
├── database/             # PostgreSQL RLS isolation verification SQL (verify_rls.sql)
├── docs/                 # Free-tier limits benchmark & per-phase progress checklist
├── .python-version       # Root Python version pin (3.13.5)
├── LICENSE               # MIT License
└── render.yaml           # Render Free Web Service config (512 MB RAM, --workers 1, /api/v1/health)
```

---

## Setup Instructions (Local Development)

### 1. Backend (FastAPI + Alembic)

```powershell
cd C:\Projects\novavideo-ai\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit backend/.env with your Supabase DB URI, Supabase keys, Cloudflare credentials, and HF Read token
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

- Health check: `http://127.0.0.1:8000/api/v1/health`
- Readiness check: `http://127.0.0.1:8000/api/v1/system/readiness`

> **Note on Cloudflare Vision Safety:** `@cf/meta/llama-3.2-11b-vision-instruct` requires accepting Meta's community license once (`{"prompt": "agree"}`) per Cloudflare account; the backend helper handles or surfaces exact guidance if unaccepted.

### 2. Frontend (React + Vite)

```powershell
cd C:\Projects\novavideo-ai\frontend
npm install
Copy-Item .env.example .env
# Add VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY (public keys only — never place secrets here!)
npm run dev
```

Open `http://localhost:5173`.

### 3. Run Automated Tests (Isolated DB, Zero Real AI Calls)

```powershell
cd C:\Projects\novavideo-ai\backend
.\.venv\Scripts\python.exe -m pytest -v
cd C:\Projects\novavideo-ai\frontend
npm run build
```

Optional live PostgreSQL RLS verification (inside a rolled-back transaction):

```powershell
$env:RUN_PG_RLS_TEST="1"; .\.venv\Scripts\python.exe -m pytest tests/test_rls_postgres.py -v
```

### 4. Promoting an Admin User (Database-Only, No Public Endpoint)

Admin authorization comes strictly from PostgreSQL table `public.user_roles`. There is **no** public signup, API route, or UI toggle to elevate privileges.

1. Sign in once with Google so your row exists in `public.profiles`.
2. In **Supabase Dashboard → SQL Editor**, run:

```sql
INSERT INTO public.user_roles (id, user_id, role)
SELECT gen_random_uuid(), p.id, 'admin'
FROM public.profiles p
WHERE lower(p.email) = lower('your-email@gmail.com')
ON CONFLICT (user_id, role) DO NOTHING;
```

3. Click **Sync Balance** on `/app/dashboard` — **Admin Panel** will appear in the navigation menu for that account only.

---

## Free Production Deployment Summary (Phase 10)

- **Backend (Render Free — `$0/mo`):** Python `3.13.5`, `rootDir: backend`, build verifies `ffmpeg` (`resolve_ffmpeg_executable`), start command runs idempotent `python -m alembic upgrade head` (since Render Free excludes Pre-deploy commands) followed by single-worker `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1 --proxy-headers`, health check `/api/v1/health`, and strict `FRONTEND_ORIGINS=https://novavideo-ai-orpin.vercel.app`.
- **Frontend (Vercel Hobby — `$0/mo`):** Vite project with `Root Directory: frontend`, [frontend/vercel.json](frontend/vercel.json) SPA rewrite so `/login`, `/auth/callback`, and `/app/*` never return `404` on refresh, and public-only `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_PUBLISHABLE_KEY`.
- **Auth Wiring (Supabase + Google Cloud):** Supabase Auth `Site URL` (`https://novavideo-ai-orpin.vercel.app`) + `Redirect URLs` (`https://novavideo-ai-orpin.vercel.app/auth/callback`) and Google Auth Platform Publishing Status set to **`In production`** (basic non-sensitive scopes only).

---

## Verified Free-Tier Limits & Quotas

| Resource | Free Allocation | App Guardrail (`system_settings` / Config) |
| :--- | :--- | :--- |
| **Supabase Database** | 500 MB storage, ~500 MB RAM, pauses after 7 days inactivity | Session Pooler URI (`5432`) for IPv4 networks (`pool_size=5`, `pool_pre_ping=True`) |
| **Supabase Storage** | 1 GB total across buckets, 5 GB egress/month | Private bucket (`novavideo-private`), **`50 MB`** cap per user, `10 MB` max upload, signed URLs only |
| **Cloudflare Workers AI** | **10,000 Neurons/day** (resets `00:00 UTC`) | **`9,500 Neurons/day`** guardrail + `100` daily image cap (counts safety & translation calls too) |
| **Hugging Face ZeroGPU** | **300 GPU seconds/day** (resets 24h after first run) | **`300s/day`** shared pool across Wan T2V/I2V & LTX-2.3 + `15` daily video cap + `concurrency=1` lock (optional user BYOK token bypasses app GPU pool) |
| **Render Free Backend** | 750 hours/month, 512 MB RAM, 0.1 CPU, 5 GB egress, 15m idle sleep, ephemeral disk | Zero local ML weights; `--workers 1`; bounded memory; DB persistence + startup interrupted-job recovery |
| **Vercel Hobby Frontend** | 100 GB data transfer/month, 1M CDN requests/month, 100 deploys/day | Personal/non-commercial portfolio build only |

---

## Known Limitations

- **ZeroGPU Public Queue Wait & Daily Pool:** Video jobs depend on public Hugging Face ZeroGPU shared capacity and the `300s/day` free allowance; high demand can increase queue wait times or return `429` quota exhaustion (always triggering exact credit refunds).
- **Render Free Cold Starts:** After 15 minutes of inactivity, Render Free spins down until the next HTTP request (~30–60s cold start). Any interrupted in-flight jobs are automatically marked failed and refunded once on backend startup (`recover_interrupted_jobs`), while stale jobs also auto-refund on reads.
- **Supabase Free 7-Day Inactivity Pause:** Free Supabase projects automatically pause after 7 days with zero database activity and must be unpaused manually from the Supabase Dashboard before traffic resumes.
- **Third-Party Gradio Space Availability:** Video inference depends on external community/partner Gradio Spaces (`HF_VIDEO_SPACE`, `HF_I2V_SPACE`, `HF_LTX_VIDEO_SPACE`). Space IDs can be changed via `.env` / Render environment settings without code modifications.
- **Burst Rate Limits & Daily Caps:** Per-user burst rate limiting returns `429 Retry-After` (`30 req/60s` on generation + `/auth/sync`; `40 req/60s` on prompt helpers), alongside shared daily image/video/neuron/ZeroGPU caps and a `50 MB/user` storage limit.
- **`6s` / `8s` Wan Chaining Transition:** Because Wan 2.2 ZeroGPU Spaces cap single generations at `5.0s` (`80` frames @ `16 fps`), `6s` (`3s + 3s`) and `8s` (`4s + 4s`) extract Clip 1's last frame for Clip 2 (I2V) and join with `ffmpeg -c copy`; a subtle transition can appear at the midpoint, and output stays silent `480p`.
- **LTX-2.3 `1024p (Upscaled)` Ratio Scope:** `1024p (Upscaled)` is `1536×1024` (`3:2`), `1024×1536` (`2:3`), or `1024×1024` (`1:1`) — hidden for `16:9`, `9:16`, `4:3`, and `3:4` to fit safely within the Space's ZeroGPU execution budget (`2s`, `3s`, or `4s`).
- **Clip Trim Postponed:** Project storyboard assembly and sequential playback are live, while destructive clip trimming (`Clip Trim`) remains disabled and marked **Coming soon**.

---

## Licenses & Model Terms

- **Application Code:** Licensed under the [MIT License](LICENSE) for open portfolio/educational use (zero commercial billing), strictly respecting all upstream free-tier non-commercial and revenue terms.
- **Wan 2.2 (`Wan-AI/Wan2.2-T2V-A14B` / `I2V-A14B`):** Apache License 2.0.
- **Black Forest Labs FLUX.1 schnell (`@cf/black-forest-labs/flux-1-schnell`):** Apache License 2.0.
- **Lightricks LTX-2.3 (`Upsampler/ltx-video` / `Lightricks/LTX-2.3`):** **LTX-2 Community License Agreement** — free for research, personal portfolio, and commercial usage under **\$10M USD annual revenue** ([License Text](https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2)).
- **Meta Llama (`llama-3.1-8b-instruct-fast`, `llama-guard-3-8b`, `llama-3.2-11b-vision-instruct`) & FLUX.2 klein (`flux-2-klein-4b`):** Governed by Cloudflare Workers AI & respective Meta Llama Community / BFL Community model licenses (`Llama 3.2 Vision` requires accepting the Meta license once in Cloudflare).

---

## Screenshots (Placeholders — Add Captures to `docs/screenshots/`)

- **Landing Page & Pricing:** `<!-- ![Landing Page](docs/screenshots/landing.png) -->`
- **Image Studio (7 Aspect Ratios + Editing):** `<!-- ![Image Studio](docs/screenshots/image-studio.png) -->`
- **Video Studio (Wan 2.2 Silent & LTX-2.3 Audio 720p):** `<!-- ![Video Studio](docs/screenshots/video-studio.png) -->`
- **My Projects & Storyboard Preview:** `<!-- ![My Projects](docs/screenshots/my-projects.png) -->`
- **Credits Wallet & Ledger:** `<!-- ![Credits](docs/screenshots/credits.png) -->`
- **Admin Panel:** `<!-- ![Admin Panel](docs/screenshots/admin-panel.png) -->`
