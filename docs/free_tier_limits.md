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
  - **`@cf/black-forest-labs/flux-1-schnell`** (`1:1` Text-to-Image):
    - Cost: **4.80 Neurons** per 512×512 tile + **9.60 Neurons** per step (~**58 Neurons** at `standard` 4 steps / **3 credits**; ~**96 Neurons** at `high_quality` 8 steps / **5 credits**).
    - Supported params on Workers AI: `prompt` (1–2048 chars), `steps` (max 8), `seed` (optional).
    - **Important constraint:** Workers AI `flux-1-schnell` does **not** process `width`, `height`, `guidance`, or `negativePrompt` parameters (`1:1` only). Therefore, non-`1:1` Text-to-Image ratios automatically route to `flux-2-klein-4b` (`standard` quality, fixed 4 steps, **5 credits**).
  - **`@cf/black-forest-labs/flux-2-klein-4b`** (Non-`1:1` Text-to-Image + Image-to-Image editing — `5 credits`):
    - Cost (Text-to-Image, no input image): **104.20 Neurons** per first MP output (1 MP minimum -> ~**105 Neurons** per `<= 1 MP` output).
    - Cost (Image-to-Image editing): **104.20 Neurons/MP** output + **21.48 Neurons/MP** input image (~**126 Neurons** rectangular / ~**131 Neurons** `1:1` `1024×1024`).
    - Input format: `multipart/form-data`, fixed **4 steps** (not adjustable); for editing, `input_image_0` strictly **< 512×512 px** (backend validates type/size ≤ 10 MB via Pillow, strips EXIF, and scales below 512px cleanly).
    - Output aspect ratios supported (`<= 1 MP` free-tier safe targets): `1:1` (1024×1024), `16:9` (1280×720), `9:16` (720×1280), `4:3` (1024×768), `3:4` (768×1024), `3:2` (1152×768), `2:3` (768×1152).
  - **Content Moderation, Vision Safety & Prompt Normalization on Workers AI (sharing the 10,000 Neurons/day pool):**
    - `@cf/meta/llama-3.2-11b-vision-instruct` (uploaded image fail-closed safety inspection & real-person check): ~4,410 Neurons / 1M input tokens, ~61,493 Neurons / 1M output tokens (~16 Neurons per inspection). **Requires one-time Meta license acceptance (`{"prompt": "agree"}`).**
    - `@cf/meta/llama-guard-3-8b` (prompt & combined context safety classification): ~44,003 Neurons / 1M input tokens, ~2,730 Neurons / 1M output tokens (~10 Neurons per check).
    - `@cf/meta/llama-3.1-8b-instruct-fast` (multilingual detection & normalization to English, optional video motion prompt enhancement, and real-person context review): ~4,119 Neurons / 1M input tokens and ~34,868 Neurons / 1M output tokens (~8 Neurons per translation call, ~10 Neurons per optional prompt enhancement).
    - **App-Wide Cloudflare Neuron Guardrail:** Tracked in `system_settings` (`daily_cf_neurons_usage` / `daily_cf_neuron_limit` = **9,500 Neurons/day** default, resetting at `00:00 UTC`), counting translation, text safety, vision safety (even when blocked), and image generation/editing calls.

---

## 3. Hugging Face ZeroGPU (Free Personal Account + `gradio_client`)

- **Cost:** $0/month (Free personal Hugging Face account; no credit card required).
- **Daily GPU Quota:** **5 minutes (300 seconds) of ZeroGPU compute per day** for authenticated free accounts (`HF_TOKEN` required; unauthenticated/guest calls only get 2 minutes and low queue priority).
- **Quota Reset:** Resets **24 hours after the first GPU usage** of the cycle.
- **Per-Call Execution Cap:** Individual `@spaces.GPU` calls are typically capped at **60–120 seconds** depending on the Space decorator.
- **Behavior When Exhausted:** Returns HTTP `429` / ZeroGPU quota-exceeded error. NovaVideo AI must refund the job's credits atomically and display: `"Today's free GPU quota is finished. Please try again later."`
- **Verified Live Space (`Upsampler/wan-2-2-14b-text-to-video`):**
  - Model: `Wan-AI/Wan2.2-T2V-A14B-Diffusers` + 4-step Lightning LoRA + FP8 + AoTI compilation (`hw=zero-a10g`).
  - Endpoint: `/generate_video` (returns MP4 at 16 fps + seed).
  - Supported settings verified from live `app.py` & `gradio_client.view_api()`:
    - Duration: max `5.0s` (8–80 frames @ 16 fps) -> NovaVideo AI exposes **`3 seconds`** (~`31s` GPU, `8 cr`) and **`4 seconds`** (~`39s` GPU, `10 cr`) natively (`6s`/`8s` via chaining).
    - Resolution: **`480p` only** (`832×480` for `16:9`, `480×832` for `9:16`, `640×640` for `1:1`, `768×576` for `4:3`, `576×768` for `3:4`); `720p` is unsupported on this Space.
    - Negative prompt: Supported.
  - **Estimated ZeroGPU Consumption per Video:** `@spaces.GPU(duration=get_duration)` reserves **~31s (`3s`) or ~39s (`4s`)** at `steps=4, guidance_scale=1.0, guidance_scale_2=1.0` (avoiding the Space's `2.2×` CFG multiplier; up to **`7–9` Wan videos/day** within 300s/day).
  - **Actual Observed End-to-End Test Timing (Phase 6 Live Run):** Job `98a8a976-92cf-449b-9c79-6cb595e1d6f7` (`4s`, `480p`, `16:9` `832×480` on `Upsampler/wan-2-2-14b-text-to-video`) completed end-to-end (including ZeroGPU queue wait + inference + private Supabase MP4 upload) in **`62.68s` (`62,676 ms`)** with MP4 size **`334,949 bytes`** (`~327 KB`).
- **Verified Live Synchronized-Audio Space (`Upsampler/ltx-video`, fallback-compatible with `Lightricks/LTX-2-3`, T2V + I2V `2s/3s/4s`):**
  - Model: `Lightricks/LTX-2.3` Distilled 2-Stage Pipeline (`hw=zero-a10g`, `24 fps` native synchronized audio, dynamic ZeroGPU formula `int(min(110, max(20, 15 + 0.55 * mpx_frames)))`, no `xlarge` `2×` quota drain).
  - License: **LTX-2 Community License Agreement** (free for personal/portfolio and commercial revenue < \$10M USD/yr).
  - Endpoint: `/generate_video` (`input_image` optional, `prompt`, `duration`, `enhance_prompt=False`, `seed`, `randomize_seed`, `height`, `width` on `/64` grid).
  - Supported Tiers & Credit Pricing (`2s` / `3s` / `4s`):
    - **`480p / 512p (Audio)` (`2s = 8 cr` / `3s = 12 cr` / `4s = 15 cr`, ~`22–39s` ZeroGPU depending on duration & ratio):** `16:9` (`896×512`), `9:16` (`512×896`), `1:1` (`512×512`), `4:3` (`768×576`), `3:4` (`576×768`), `3:2` (`768×512`), `2:3` (`512×768`). At `512×512` (`2s = 22s`, `3s = 25s`, `4s = 28s`), supports **`10–13+` audio videos/day** within a single `300s/day` HF token.
    - **`720p (Audio)` (`2s = 12 cr` / `3s = 16 cr` / `4s = 20 cr`, ~`31–63s` ZeroGPU):** `16:9` (`1280×704`), `9:16` (`704×1280`), `1:1` (`768×768`), `4:3` (`1024×768`), `3:4` (`768×1024`), `3:2` (`1152×768`), `2:3` (`768×1152`).
    - **`1024p (Upscaled)` (`2s = 14 cr` / `3s = 18 cr` / `4s = 20 cr`, ~`57–98s` ZeroGPU):** Only ratios within tested bounds: `1:1` (`1024×1024`), `3:2` (`1536×1024`), `2:3` (`1024×1536`). Hidden & rejected (`422`) for `16:9`, `9:16`, `4:3`, `3:4`.
  - **Shared Daily ZeroGPU Budget:** Wan T2V, Wan I2V, and LTX-2.3 share ONE `daily_hf_gpu_seconds_limit` (`300s/day` default) and ONE `_VIDEO_PROVIDER_LOCK` (`concurrency=1`). App-wide `daily_video_generation_limit` defaults to **`15` videos/day** so short `2s/3s` `512p` LTX or `3s/4s` Wan clips can maximize a single free `300s/day` token (~`7–13` videos/day in practice depending on duration/resolution).
- **Verified Live Image-to-Video Space (`zerogpu-aoti/wan2-2-fp8da-aoti-faster`, compatible with `Upsampler/wan-2-2-14b-image-to-video`):**
  - Model: `Wan-AI/Wan2.2-I2V-A14B` + 4-step Lightning LoRA + FP8 AoTI (`hw=zero-a10g`).
  - Endpoint: `/generate_video` (`input_image`, `prompt`, `steps=4`, `negative_prompt`, `duration_seconds`, `guidance_scale`, `guidance_scale_2`, `seed`, `randomize_seed`; optional `end_image=None` when exposed by the Space).
  - Supported settings verified from live `app.py` & `gradio_client.view_api()`:
    - Duration: `MIN_FRAMES_MODEL=8` (`0.5s`) to `MAX_FRAMES_MODEL=80` (`5.0s`) @ `16 fps` -> NovaVideo AI exposes **`3 seconds`** (`8 credits`) and **`4 seconds`** (`10 credits`) @ `480p`.
    - Dimensions: `480p` band (`MIN_DIM=480`, `MAX_DIM=832`, `SQUARE_DIM=640`), auto-matched from uploaded image aspect ratio (`832×480`, `480×832`, `640×640`).
    - ZeroGPU Reservation: `@spaces.GPU(duration=steps*15)` reserves **`60 seconds`** at `steps=4` (~5 I2V clips max per 300s free daily quota).
  - **NovaVideo AI Guardrails:** App-wide `daily_video_generation_limit` defaults to **`15` videos/day** AND `daily_hf_gpu_seconds_limit` defaults to **`300` seconds/day** in `system_settings` (actual elapsed GPU seconds recorded per run), uploaded images (`<= 10 MB`, `PNG`/`JPEG`/`WebP`) are EXIF-stripped and fail-closed safety checked (`@cf/meta/llama-3.2-11b-vision-instruct` + `@cf/meta/llama-guard-3-8b` + translation neurons counted), concurrency strictly capped to **1 active video provider job** across T2V + I2V (`_VIDEO_PROVIDER_LOCK`), and Space IDs configurable via `HF_VIDEO_SPACE`, `HF_I2V_SPACE`, and `HF_LTX_VIDEO_SPACE` in `backend/.env`.
  - **Optional BYOK (Personal Hugging Face Token):** Authenticated users can optionally store their own free Hugging Face Read token in **Settings** (`PUT /api/v1/settings/hf-token`, Fernet-encrypted at rest via `BYOK_ENCRYPTION_KEY`, never returned or logged, removable via `DELETE`). When active, that user's Video Studio jobs run on their personal token and do not count against or get blocked by the app-wide ZeroGPU budget; invalid tokens (`401`/`403`) or exhausted personal ZeroGPU quotas fail with clear user errors and an exact single credit refund without falling back to the server `HF_TOKEN`.
- **Extended `6s` (`15` credits) & `8s` (`20` credits) `480p` Chaining Strategy (No Looping / No Slow-Down):**
  - Wan 2.2 ZeroGPU Spaces hard-cap single clips at `80` frames (`5.0s` @ `16 fps`), so `6s` (`3s + 3s`) and `8s` (`4s + 4s`) extract Clip 1's last frame via `ffmpeg`, pass it into Clip 2 (I2V), and join both real MP4 streams via `ffmpeg -f concat -safe 0 -c copy` (stream copy, ~20–40 MB RAM — well within Render Free's **512 MB RAM** limit; Render's Debian 12 Native Python Runtime preinstalls `ffmpeg` globally, with `imageio-ffmpeg` fallback for local Windows).
  - ZeroGPU consumption per chained video: **~100 GPU seconds** (T2V Clip 1 `~40s` + I2V Clip 2 `60s`) or **~120 GPU seconds** (I2V Clip 1 `60s` + I2V Clip 2 `60s`), allowing ~3 chained clips/day within the 300s free limit. If Clip 2 fails mid-chain, 100% of credits are refunded once while consumed Clip 1 GPU seconds are accurately logged.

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
