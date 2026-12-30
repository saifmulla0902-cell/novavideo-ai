# NovaVideo AI

> Zero-cost AI video and image generation SaaS platform (portfolio/resume project) built with React + Vite + TypeScript + Tailwind CSS on the frontend, FastAPI + SQLAlchemy + Alembic on the backend, Supabase (PostgreSQL, Auth, Private Storage), Cloudflare Workers AI (images), and Hugging Face ZeroGPU Spaces (video via `gradio_client`).

## Current Status: Phase 6 — Text-to-Image & Text-to-Video Active

See [docs/PHASE_CHECKLIST.md](docs/PHASE_CHECKLIST.md) for current phase progress and [docs/free_tier_limits.md](docs/free_tier_limits.md) for verified zero-cost provider limits.

> **Third-Party AI Data Notice:** User prompts submitted for image or video generation are sent from the FastAPI backend to external free-tier AI inference providers — specifically **Cloudflare Workers AI** (`@cf/black-forest-labs/flux-1-schnell`, `@cf/meta/llama-3.1-8b-instruct-fast`, `@cf/meta/llama-guard-3-8b`) and the configured third-party **Hugging Face ZeroGPU Space** (`HF_VIDEO_SPACE`, currently `Upsampler/wan-2-2-14b-text-to-video`). Do not include sensitive personal or confidential data inside generation prompts. Generated outputs are saved privately to your Supabase Storage bucket (`novavideo-private`) and accessed only via short-lived signed URLs.

## Project Structure

```text
novavideo-ai/
├── frontend/    # React + Vite + TypeScript + Tailwind CSS SPA (Vercel Hobby)
├── backend/     # FastAPI + Pydantic + SQLAlchemy + Alembic API & worker (Render Free)
├── database/    # Database schema notes & Supabase SQL/RLS verification scripts (Phase 3+)
└── docs/        # Verified free-tier documentation, architecture, and phase checklists
```

Frontend and backend are completely separate applications communicating over HTTP (`/api/v1`).

## Architecture Overview (Target)

```mermaid
flowchart LR
    U[User Browser] --> FE[React + Vite Frontend\nVercel Hobby]
    FE -->|Google OAuth / JWT| AUTH[Supabase Auth]
    FE -->|REST API + Bearer JWT| BE[FastAPI Backend + Background Worker\nRender Free]
    BE -->|SQLAlchemy / Alembic| DB[(Supabase PostgreSQL + RLS)]
    BE -->|Signed URLs / Private Upload| ST[(Supabase Storage Private Bucket)]
    BE -->|Image AI + Moderation/Prompt| CF[Cloudflare Workers AI\n10,000 Neurons/day Free]
    BE -->|gradio_client| HF[Hugging Face ZeroGPU Space\nWan Family - 300s GPU/day Free]
```

## Quick Start (Local Development — Phase 1)

### 1. Backend (FastAPI)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --port 8000
```

Verify health endpoint: `http://127.0.0.1:8000/api/v1/health`

Run backend tests:

```powershell
cd backend
pytest
```

### 2. Frontend (React + Vite)

In a separate terminal:

```powershell
cd frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Open `http://localhost:5173`.

## Promoting an Admin User (Database-Only, No Public Endpoint)

Admin privileges are stored strictly in PostgreSQL table `public.user_roles` (`role = 'admin'`). There is **no** public signup, API endpoint, or UI button to promote an account to admin.

1. First sign in once with your Google account so your profile row exists in `public.profiles`.
2. Open **Supabase Dashboard -> SQL Editor** and run:

```sql
INSERT INTO public.user_roles (id, user_id, role)
SELECT gen_random_uuid(), p.id, 'admin'
FROM public.profiles p
WHERE lower(p.email) = lower('your-email@gmail.com')
ON CONFLICT (user_id, role) DO NOTHING;
```

3. Click **Sync Balance** or refresh the app (`/app/dashboard`) — the **Admin Panel** item will appear in the sidebar for that account only.

## Zero-Cost Guarantee

All planned services run strictly on free tiers with no credit card, paid plan, or paid fallback:
- Frontend: Vercel Hobby (personal/non-commercial portfolio use)
- Backend: Render Free Web Service
- Auth / DB / Storage: Supabase Free Plan
- Image AI / Prompt Helpers: Cloudflare Workers AI Free Allocation
- Video AI: Hugging Face ZeroGPU Free Tier

*(Live link and demo video link will be added in Phase 10 after deployment.)*
