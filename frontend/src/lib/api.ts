export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
}

export interface ReadinessResponse {
  database_configured: boolean;
  supabase_auth_configured: boolean;
  image_provider_configured: boolean;
  video_provider_configured: boolean;
  provider_message: string;
}

export interface ProfileOut {
  id: string;
  email: string;
  full_name: string | null;
  avatar_url: string | null;
  auth_provider: string;
  storage_used_bytes: number;
  signup_cycle_anchor: string;
  last_login_at: string;
  created_at: string;
}

export interface WalletOut {
  id: string;
  wallet_type: "video" | "image";
  balance: number;
  daily_allowance: number;
  cycle_started_at: string;
  next_reset_at: string;
}

export interface WalletsSummaryOut {
  video: WalletOut;
  image: WalletOut;
}

export interface DefaultProjectOut {
  id: string;
  title: string;
  is_default: boolean;
}

export interface AuthUserStateResponse {
  profile: ProfileOut;
  roles: string[];
  wallets: WalletsSummaryOut;
  default_project: DefaultProjectOut | null;
}

export interface AuthSyncResponse extends AuthUserStateResponse {
  first_login_created: boolean;
}

export interface AppDailyUsageOut {
  image_used: number;
  image_limit: number;
  video_used: number;
  video_limit: number;
  cf_neurons_used?: number;
  cf_neurons_limit?: number;
  hf_gpu_seconds_used?: number;
  hf_gpu_seconds_limit?: number;
}

export interface CreditsBalanceResponse {
  video: WalletOut;
  image: WalletOut;
  app_daily_usage: AppDailyUsageOut;
}

export interface CreditLedgerEntryOut {
  id: string;
  wallet_type: "video" | "image";
  entry_type: "signup_grant" | "daily_reset" | "reserve" | "refund" | "admin_adjustment";
  amount_delta: number;
  balance_after: number;
  job_id: string | null;
  description: string;
  created_at: string;
}

export interface CreditHistoryResponse {
  items: CreditLedgerEntryOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface PricingItemOut {
  setting_key: string;
  media_type: "video" | "image";
  credit_cost: number;
  spec_json: Record<string, string | number>;
  is_active: boolean;
}

export interface PricingListResponse {
  video: PricingItemOut[];
  image: PricingItemOut[];
  daily_allowances: Record<string, number>;
}

export interface QuoteRequest {
  media_type: "image" | "video";
  quality?: "standard" | "high_quality" | "standard_editing";
  aspect_ratio?: string;
  duration_seconds?: 2 | 3 | 4 | 6 | 8;
  resolution?: "480p" | "512p" | "720p" | "1024p_upscaled";
  engine?: "wan" | "ltx";
  job_type?: "text_to_video" | "image_to_video";
  steps?: number;
}

export interface QuoteResponse {
  wallet_type: "image" | "video";
  pricing_key: string;
  credit_cost: number;
  current_balance: number;
  balance_after: number;
  can_afford: boolean;
  quota_available: boolean;
  reason: string | null;
  daily_used: number;
  daily_limit: number;
  cf_neurons_used?: number;
  cf_neurons_limit?: number;
  hf_gpu_seconds_used?: number;
  hf_gpu_seconds_limit?: number;
  using_personal_hf_token?: boolean;
}

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") || "http://127.0.0.1:8000";

async function parseErrorMessage(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: string };
    if (body?.detail) return body.detail;
  } catch {
    // Fallback to HTTP status text
  }
  return `Request failed with HTTP ${res.status}`;
}

export async function fetchBackendDiagnostics(): Promise<{
  health: HealthResponse;
  readiness: ReadinessResponse;
}> {
  const [healthRes, readyRes] = await Promise.all([
    fetch(`${API_BASE_URL}/api/v1/health`),
    fetch(`${API_BASE_URL}/api/v1/system/readiness`),
  ]);

  if (!healthRes.ok || !readyRes.ok) {
    throw new Error(`Backend responded with HTTP ${healthRes.status}/${readyRes.status}`);
  }

  const health = (await healthRes.json()) as HealthResponse;
  const readiness = (await readyRes.json()) as ReadinessResponse;
  return { health, readiness };
}

export async function syncAuthUser(accessToken: string): Promise<AuthSyncResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/auth/sync`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as AuthSyncResponse;
}

export async function fetchAuthMe(accessToken: string): Promise<AuthUserStateResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/auth/me`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as AuthUserStateResponse;
}

export async function fetchCreditsBalance(accessToken: string): Promise<CreditsBalanceResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/credits/balance`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as CreditsBalanceResponse;
}

export async function fetchCreditsHistory(
  accessToken: string,
  params?: { wallet_type?: "video" | "image"; limit?: number; offset?: number },
): Promise<CreditHistoryResponse> {
  const query = new URLSearchParams();
  if (params?.wallet_type) query.set("wallet_type", params.wallet_type);
  if (params?.limit) query.set("limit", String(params.limit));
  if (params?.offset) query.set("offset", String(params.offset));
  const qs = query.toString();

  const res = await fetch(`${API_BASE_URL}/api/v1/credits/history${qs ? `?${qs}` : ""}`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as CreditHistoryResponse;
}

export async function fetchCreditsPricing(): Promise<PricingListResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/credits/pricing`);
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as PricingListResponse;
}

export async function fetchGenerationQuote(
  accessToken: string,
  payload: QuoteRequest,
): Promise<QuoteResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/generations/quote`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as QuoteResponse;
}

export interface ImageCapabilitiesResponse {
  provider_name: string;
  model_id: string;
  is_configured: boolean;
  provider_message: string;
  supported_aspect_ratios: string[];
  supported_qualities: string[];
  supports_negative_prompt: boolean;
  max_prompt_length: number;
  storage_used_bytes: number;
  storage_cap_bytes: number;
}

export interface ImageEditCapabilitiesResponse {
  provider_name: string;
  model_id: string;
  vision_safety_model: string;
  is_configured: boolean;
  provider_message: string;
  supported_aspect_ratios: string[];
  supported_input_mime_types: string[];
  max_input_bytes: number;
  max_input_dimension: number;
  max_prompt_length: number;
  credit_cost: number;
  cf_neurons_used: number;
  cf_neurons_limit: number;
  storage_used_bytes: number;
  storage_cap_bytes: number;
}

export interface MediaAssetOut {
  id: string;
  job_id: string | null;
  project_id: string | null;
  media_type: "image" | "video";
  storage_bucket: string;
  storage_path: string;
  mime_type: string;
  file_size_bytes: number;
  width: number | null;
  height: number | null;
  duration_seconds: number | null;
  aspect_ratio: string | null;
  prompt_snapshot: string;
  settings_snapshot: Record<string, unknown>;
  is_reported: boolean;
  report_reason: string | null;
  created_at: string;
  preview_url: string | null;
  preview_error: string | null;
}

export interface GenerationJobOut {
  id: string;
  project_id: string | null;
  job_type: string;
  status: string;
  status_label: string;
  original_prompt: string;
  normalized_prompt: string | null;
  negative_prompt: string | null;
  detected_language: string | null;
  provider_name: string | null;
  model_name: string | null;
  settings_json: Record<string, unknown>;
  credit_cost: number;
  refunded: boolean;
  error_message: string | null;
  duration_ms: number | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  media: MediaAssetOut | null;
}

export interface GenerationCreateResponse {
  job: GenerationJobOut;
  remaining_balance: number;
  replayed: boolean;
}

export interface GenerationStatusResponse {
  job: GenerationJobOut;
}

export interface GenerationListResponse {
  items: GenerationJobOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface MediaListResponse {
  items: MediaAssetOut[];
  total: number;
  limit: number;
  offset: number;
  storage_used_bytes: number;
  storage_cap_bytes: number;
}

export interface MediaDownloadResponse {
  media_id: string;
  download_url: string;
  filename: string;
  mime_type: string;
  expires_at: string;
}

export interface MediaDeleteResponse {
  deleted_id: string;
  storage_used_bytes: number;
}

export interface PromptAnalysisResponse {
  original_prompt: string;
  normalized_prompt: string;
  detected_language: string;
  detected_language_name: string;
  was_translated: boolean;
  used_ai_normalization: boolean;
  is_safe: boolean;
  moderation_reason: string | null;
}

export interface PromptEnhanceResponse {
  original_prompt: string;
  normalized_prompt: string;
  enhanced_prompt: string;
  detected_language: string;
  detected_language_name: string;
  was_translated: boolean;
  used_ai_normalization: boolean;
  used_ai_enhancement: boolean;
  is_safe: boolean;
  moderation_reason: string | null;
}

export async function fetchImageCapabilities(
  accessToken: string,
): Promise<ImageCapabilitiesResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/generations/image/capabilities`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as ImageCapabilitiesResponse;
}

export async function fetchImageEditCapabilities(
  accessToken: string,
): Promise<ImageEditCapabilitiesResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/generations/image-edit/capabilities`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as ImageEditCapabilitiesResponse;
}

export async function createImageEditGeneration(
  accessToken: string,
  payload: {
    imageFile: File;
    prompt: string;
    aspect_ratio: string;
    confirm_image_rights: boolean;
    project_id?: string | null;
  },
  idempotencyKey: string,
): Promise<GenerationCreateResponse> {
  const form = new FormData();
  form.append("image", payload.imageFile);
  form.append("prompt", payload.prompt);
  form.append("aspect_ratio", payload.aspect_ratio);
  form.append("confirm_image_rights", payload.confirm_image_rights ? "true" : "false");
  if (payload.project_id) {
    form.append("project_id", payload.project_id);
  }

  const res = await fetch(`${API_BASE_URL}/api/v1/generations/image-edit`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Idempotency-Key": idempotencyKey,
    },
    body: form,
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as GenerationCreateResponse;
}

export async function analyzePromptText(
  accessToken: string,
  prompt: string,
  mediaType: "image" | "video" = "image",
): Promise<PromptAnalysisResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/prompts/analyze`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ prompt, media_type: mediaType }),
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as PromptAnalysisResponse;
}

export async function enhancePromptText(
  accessToken: string,
  prompt: string,
  mode: "text_to_video" | "image_to_video" = "text_to_video",
): Promise<PromptEnhanceResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/prompts/enhance`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ prompt, mode }),
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as PromptEnhanceResponse;
}

export async function createImageGeneration(
  accessToken: string,
  payload: {
    prompt: string;
    quality: "standard" | "high_quality";
    aspect_ratio: string;
    project_id?: string | null;
  },
  idempotencyKey: string,
): Promise<GenerationCreateResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/generations/image`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as GenerationCreateResponse;
}

export async function fetchGenerationStatus(
  accessToken: string,
  jobId: string,
): Promise<GenerationStatusResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/generations/${jobId}/status`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as GenerationStatusResponse;
}

export async function fetchGenerationsHistory(
  accessToken: string,
  params?: { media_type?: string; status?: string; limit?: number; offset?: number },
): Promise<GenerationListResponse> {
  const query = new URLSearchParams();
  if (params?.media_type) query.set("media_type", params.media_type);
  if (params?.status) query.set("status", params.status);
  if (params?.limit) query.set("limit", String(params.limit));
  if (params?.offset) query.set("offset", String(params.offset));
  const qs = query.toString();

  const res = await fetch(`${API_BASE_URL}/api/v1/history${qs ? `?${qs}` : ""}`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as GenerationListResponse;
}

export async function fetchMediaList(
  accessToken: string,
  params?: { media_type?: string; limit?: number; offset?: number },
): Promise<MediaListResponse> {
  const query = new URLSearchParams();
  if (params?.media_type) query.set("media_type", params.media_type);
  if (params?.limit) query.set("limit", String(params.limit));
  if (params?.offset) query.set("offset", String(params.offset));
  const qs = query.toString();

  const res = await fetch(`${API_BASE_URL}/api/v1/media${qs ? `?${qs}` : ""}`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as MediaListResponse;
}

export async function fetchMediaDownloadUrl(
  accessToken: string,
  mediaId: string,
): Promise<MediaDownloadResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/media/${mediaId}/download`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as MediaDownloadResponse;
}

export async function deleteMediaItem(
  accessToken: string,
  mediaId: string,
): Promise<MediaDeleteResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/media/${mediaId}`, {
    method: "DELETE",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as MediaDeleteResponse;
}

export async function reportMediaItem(
  accessToken: string,
  mediaId: string,
  reason: string,
): Promise<MediaAssetOut> {
  const res = await fetch(`${API_BASE_URL}/api/v1/media/${mediaId}/report`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ reason }),
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as MediaAssetOut;
}

export interface VideoEngineCapabilitiesOut {
  engine: "wan" | "ltx";
  display_name: string;
  provider_name: string;
  model_id: string;
  is_configured: boolean;
  provider_message: string;
  supported_durations: number[];
  supported_resolutions: string[];
  resolution_labels: Record<string, string>;
  supported_aspect_ratios: string[];
  aspect_ratios_by_resolution?: Record<string, string[]> | null;
  supports_image_to_video: boolean;
  supports_negative_prompt: boolean;
  supports_audio: boolean;
  supports_steps: boolean;
  supports_guidance: boolean;
  max_prompt_length: number;
  estimated_gpu_seconds: number;
  gpu_seconds_by_resolution?: Record<string, number>;
  credit_cost_by_resolution?: Record<string, number>;
  gpu_seconds_by_duration?: Record<string, Record<string, number>>;
  credit_costs_by_duration?: Record<string, Record<string, number>>;
}

export interface VideoCapabilitiesResponse {
  provider_name: string;
  model_id: string;
  is_configured: boolean;
  provider_message: string;
  supported_durations: number[];
  supported_resolutions: string[];
  supported_aspect_ratios: string[];
  supports_image_to_video: boolean;
  supports_negative_prompt: boolean;
  max_prompt_length: number;
  estimated_gpu_seconds: number;
  daily_video_used: number;
  daily_video_limit: number;
  hf_gpu_seconds_used?: number;
  hf_gpu_seconds_limit?: number;
  default_steps?: number;
  max_steps?: number;
  default_guidance_scale?: number;
  default_guidance_scale_2?: number;
  storage_used_bytes: number;
  storage_cap_bytes: number;
  ltx?: VideoEngineCapabilitiesOut | null;
  using_personal_hf_token?: boolean;
}

export interface VideoI2VCapabilitiesResponse {
  provider_name: string;
  model_id: string;
  vision_safety_model: string;
  is_configured: boolean;
  provider_message: string;
  supported_durations: number[];
  supported_resolutions: string[];
  supported_input_mime_types: string[];
  max_input_bytes: number;
  supports_negative_prompt: boolean;
  max_prompt_length: number;
  estimated_gpu_seconds: number;
  credit_cost: number;
  daily_video_used: number;
  daily_video_limit: number;
  hf_gpu_seconds_used: number;
  hf_gpu_seconds_limit: number;
  default_steps?: number;
  max_steps?: number;
  default_guidance_scale?: number;
  default_guidance_scale_2?: number;
  cf_neurons_used: number;
  cf_neurons_limit: number;
  storage_used_bytes: number;
  storage_cap_bytes: number;
  ltx?: VideoEngineCapabilitiesOut | null;
  using_personal_hf_token?: boolean;
}

export async function fetchVideoCapabilities(
  accessToken: string,
): Promise<VideoCapabilitiesResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/generations/video/capabilities`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as VideoCapabilitiesResponse;
}

export async function fetchVideoI2VCapabilities(
  accessToken: string,
): Promise<VideoI2VCapabilitiesResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/generations/video-i2v/capabilities`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as VideoI2VCapabilitiesResponse;
}

export async function createVideoGeneration(
  accessToken: string,
  payload: {
    prompt: string;
    enhanced_prompt?: string | null;
    negative_prompt?: string | null;
    engine?: "wan" | "ltx";
    duration_seconds: number;
    resolution: string;
    aspect_ratio: string;
    steps?: number;
    guidance_scale?: number;
    guidance_scale_2?: number;
    project_id?: string | null;
  },
  idempotencyKey: string,
): Promise<GenerationCreateResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/generations/video`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as GenerationCreateResponse;
}

export async function createVideoI2VGeneration(
  accessToken: string,
  payload: {
    imageFile: File;
    prompt: string;
    enhanced_prompt?: string | null;
    negative_prompt?: string | null;
    engine?: "wan" | "ltx";
    duration_seconds: number;
    resolution: string;
    aspect_ratio?: string;
    steps?: number;
    guidance_scale?: number;
    guidance_scale_2?: number;
    confirm_image_rights: boolean;
    project_id?: string | null;
  },
  idempotencyKey: string,
): Promise<GenerationCreateResponse> {
  const form = new FormData();
  form.append("image", payload.imageFile);
  form.append("prompt", payload.prompt);
  if (payload.enhanced_prompt) {
    form.append("enhanced_prompt", payload.enhanced_prompt);
  }
  if (payload.negative_prompt) {
    form.append("negative_prompt", payload.negative_prompt);
  }
  if (payload.engine) {
    form.append("engine", payload.engine);
  }
  form.append("duration_seconds", String(payload.duration_seconds));
  form.append("resolution", payload.resolution);
  if (payload.aspect_ratio) {
    form.append("aspect_ratio", payload.aspect_ratio);
  }
  if (payload.steps != null) {
    form.append("steps", String(payload.steps));
  }
  if (payload.guidance_scale != null) {
    form.append("guidance_scale", String(payload.guidance_scale));
  }
  if (payload.guidance_scale_2 != null) {
    form.append("guidance_scale_2", String(payload.guidance_scale_2));
  }
  form.append("confirm_image_rights", payload.confirm_image_rights ? "true" : "false");
  if (payload.project_id) {
    form.append("project_id", payload.project_id);
  }

  const res = await fetch(`${API_BASE_URL}/api/v1/generations/video-i2v`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Idempotency-Key": idempotencyKey,
    },
    body: form,
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as GenerationCreateResponse;
}

export async function cancelGenerationJob(
  accessToken: string,
  jobId: string,
): Promise<GenerationStatusResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/generations/${jobId}/cancel`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as GenerationStatusResponse;
}

export interface HFTokenStatusResponse {
  has_hf_token: boolean;
  encryption_configured: boolean;
  updated_at: string | null;
}

export async function fetchHFTokenStatus(
  accessToken: string,
): Promise<HFTokenStatusResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/settings/hf-token`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as HFTokenStatusResponse;
}

export async function saveHFToken(
  accessToken: string,
  hfToken: string,
): Promise<HFTokenStatusResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/settings/hf-token`, {
    method: "PUT",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ hf_token: hfToken }),
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as HFTokenStatusResponse;
}

export async function deleteHFToken(
  accessToken: string,
): Promise<HFTokenStatusResponse> {
  const res = await fetch(`${API_BASE_URL}/api/v1/settings/hf-token`, {
    method: "DELETE",
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return (await res.json()) as HFTokenStatusResponse;
}
