# NovaVideo AI — System Architecture

## Separation of Concerns

- `frontend/`: Standalone React + Vite + TypeScript + Tailwind CSS v4 SPA (deployed on Vercel Hobby). Never holds Supabase `service_role`, Cloudflare API tokens, or Hugging Face tokens.
- `backend/`: Standalone Python FastAPI service with Pydantic settings, SQLAlchemy ORM, Alembic migrations, and in-process background job runner (deployed on Render Free). Enforces JWT auth, credit locking/refunds, moderation, app-wide quotas, and provider adapters.
- `database/`: Database design documentation, Supabase RLS SQL scripts, and verification queries complementing Alembic migrations in `backend/alembic/`.
- `docs/`: Verified free-tier documentation, architecture diagrams, and phase progress tracking.

## Request & Job Flow (Target Architecture)

```mermaid
sequenceDiagram
    participant U as User (React SPA)
    participant S as Supabase Auth & Storage
    participant API as FastAPI (/api/v1)
    participant DB as Supabase Postgres
    participant AI as CF Workers AI / HF ZeroGPU

    U->>S: Google OAuth Sign-In
    S-->>U: Access JWT
    U->>API: POST /api/v1/generations/image (Bearer JWT + Idempotency-Key)
    API->>DB: Verify limits, reserve credits atomically, insert generation_jobs
    API-->>U: 202 Accepted (job_id, status: Preparing prompt)
    API->>AI: Moderate + Normalize Prompt + Generate Media
    AI-->>API: Media output bytes/file
    API->>S: Upload to private bucket
    API->>DB: Save media_assets, update job Completed, link project
    U->>API: Poll GET /api/v1/generations/{job_id}/status
    API-->>U: Completed + signed download URL
```

## Provider Abstraction (Section 6)

- `ImageProvider` interface: Phase 5 implements `CloudflareWorkersAIImageProvider` (`@cf/black-forest-labs/flux-1-schnell` first, then Phase 7 tests `@cf/black-forest-labs/flux-2-klein-4b` for editing).
- `VideoProvider` interface: Phase 6 implements `HuggingFaceWanZeroGPUProvider` via `gradio_client`, exposing only verified durations, resolutions, and aspect ratios returned by the active ZeroGPU Space.
