# Verified Free-Tier Limits & Guardrails (Section 0)

All limits below were verified from official provider documentation before implementation. Total monetary cost: **$0.00/month** (no paid tier, no billing card, no paid fallback).

---

## 1. Supabase (Free Plan)

- **Cost:** $0/month (no credit card required).
- **Database Size:** 500 MB per project (shared CPU, ~500 MB RAM, 2 GB max disk size).
- **File Storage:** 1 GB total across buckets (private buckets + signed download URLs included).
- **Bandwidth / Egress:** 5 GB unified network egress + 5 GB cached egress per month.
- **Auth:** 50,000 Monthly Active Users (MAUs) included; Google OAuth supported.
- **Projects & Activity:** Up to 2 active projects; pauses automatically after **1 week of inactivity** (manually unpausable from dashboard).

### NovaVideo AI Guardrails for Supabase Free Tier
- Maximum uploaded reference image size: **10 MB** (validated before upload and on signed upload/backend ingestion).
- Per-user storage quota cap: **50 MB** per user (leaving headroom within the 1 GB bucket limit for ~15–20 active demo/portfolio users; users can delete media at any time).
- All buckets remain **private**; access uses short-lived signed URLs (`expires_in = 3600s` or less) rather than public URLs.

---

## 2. Cloudflare Workers AI (Free Plan)

- **Cost:** $0/month (Workers Free plan; no card required).
- **Daily Allocation:** **10,000 Neurons/day**, resetting daily at **00:00 UTC**.
- **Behavior When Exhausted:** On the Workers Free plan, requests fail cleanly once 10,000 daily Neurons are consumed (no overage charges). NovaVideo AI surfaces: `"Today's free GPU quota is finished. Please try again later."`
- **Model Specs & Costs Verified:**
  - **`@cf/black-forest-labs/flux-1-schnell`** (Phase 5 MVP Text-to-Image):
    - Cost: **4.80 Neurons** per 512×512 tile + **9.60 Neurons** per step.
    - Supported params on Workers AI: `prompt` (1–2048 chars), `steps` (max 8), `seed` (optional).
    - **Important constraint:** Workers AI `flux-1-schnell` does **not** process `width`, `height`, `guidance`, or `negativePrompt` parameters (those are ignored by the binding). Therefore, MVP UI using `flux-1-schnell` must NOT expose unsupported custom resolution/aspect-ratio controls unless routed to a model that supports them.
  - **`@cf/black-forest-labs/flux-2-klein-4b`** (available on Workers Free; Phase 7 Image Editing / multi-aspect candidate):
    - Cost: **104.20 Neurons** per first MP (minimum 1 MP / 1024×1024) + **104.20 Neurons** per subsequent MP + **21.48 Neurons** per input image MP.
    - Input format: `multipart/form-data`, fixed **4 steps** (not adjustable), supports `prompt`, `width`, `height`, and up to 4 reference images.
  - **Content Moderation / Prompt Normalization Candidates on Workers AI:**
    - `@cf/meta/llama-guard-3-8b` (safety classification): ~44,003 Neurons / 1M input tokens, ~2,730 Neurons / 1M output tokens (tiny per prompt: <10 Neurons per check).
    - `@cf/meta/llama-3.1-8b-instruct-fast` (multilingual detection & normalization to English; fast FP8/quantized variant priced ~4,119 Neurons / 1M input tokens and ~34,868 Neurons / 1M output tokens) sharing the same 10,000 Neurons/day free pool. Only invoked on non-English or mixed-language prompts so ASCII English prompts cost 0 text Neurons.

---

## 3. Hugging Face ZeroGPU (Free Personal Account + `gradio_client`)

- **Cost:** $0/month (Free personal Hugging Face account; no credit card required).
- **Daily GPU Quota:** **5 minutes (300 seconds) of ZeroGPU compute per day** for authenticated free accounts (`HF_TOKEN` required; unauthenticated/guest calls only get 2 minutes and low queue priority).
- **Quota Reset:** Resets **24 hours after the first GPU usage** of the cycle.
- **Per-Call Execution Cap:** Individual `@spaces.GPU` calls are typically capped at **60–120 seconds** depending on the Space decorator.
- **Behavior When Exhausted:** Returns HTTP `429` / ZeroGPU quota-exceeded error. NovaVideo AI must refund the job's credits atomically and display: `"Today's free GPU quota is finished. Please try again later."`
- **Wan-Family Space Constraints (To Verify Live via `client.view_api()` in Phase 6):**
  - Accelerated ZeroGPU Spaces such as `Wan-AI/Wan2.1` and `zerogpu-aoti/wan2-2-14b-fast` / `Wan 2.2 14B Fast T2V` typically constrain generations to ~**5 seconds (81 frames at 16 fps)** and specific compiled resolutions (commonly 480p such as `832x480` or 720p `1280x720`).
  - Per Project Section 2: *only durations, resolutions, and aspect ratios verified as supported by the connected Space API will be exposed in the UI.*
  - App-wide daily video generation limit in `system_settings` must stay conservative (e.g., **5–8 videos/day** app-wide by default) so the shared 300s/day HF ZeroGPU allocation is respected truthfully.

---

## 4. Vercel (Hobby Plan — Frontend)

- **Cost:** $0/month (no overage billing; project pauses if free limits are exceeded).
- **Bandwidth & Limits:** 100 GB Fast Data Transfer/month, 10 GB Fast Origin Transfer/month, 1,000,000 CDN requests/month, 100 deployments/day, 1 concurrent build (45 min max).
- **Terms Constraint:** Strictly for **personal, non-commercial use**. Suitable for a free portfolio/resume SaaS showcase with zero billing or revenue.

---

## 5. Render (Free Web Service — Backend)

- **Cost:** $0/month (no credit card required; service suspends until next month if limits are exceeded).
- **Compute & Limits:** 750 free instance hours/month per workspace, 5 GB outbound bandwidth/month, 500 build minutes/month, 0.1 CPU, **512 MB RAM**.
- **Idle Spin-Down:** Spins down after **15 minutes** without inbound traffic; next request triggers a ~1-minute cold start.
- **Filesystem:** **Ephemeral** — local disk resets on restarts/deploys/spin-downs. All generated media and job state MUST be stored in Supabase Storage and Supabase PostgreSQL.
- **Architectural Implication:** Do not load PyTorch or local AI weights in the FastAPI container (512 MB RAM limit); offload all AI inference to Cloudflare Workers AI and Hugging Face ZeroGPU via HTTP/`gradio_client`, and recover incomplete DB jobs on startup.
