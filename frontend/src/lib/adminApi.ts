import { API_BASE_URL, type CreditLedgerEntryOut, type PricingItemOut } from "./api";

export interface AdminProviderStatusOut {
  kind: "image" | "video" | "storage";
  provider_name: string;
  model_or_target: string;
  is_configured: boolean;
  status_label: string;
  detail: string;
  completed_jobs: number;
  failed_jobs: number;
  avg_duration_ms: number | null;
}

export interface AdminOverviewResponse {
  total_users: number;
  total_generations: number;
  completed_jobs: number;
  failed_jobs: number;
  cancelled_jobs: number;
  active_jobs: number;
  total_media_assets: number;
  total_images: number;
  total_videos: number;
  total_storage_used_bytes: number;
  storage_budget_bytes: number;
  per_user_storage_cap_bytes: number;
  daily_image_used: number;
  daily_image_limit: number;
  daily_video_used: number;
  daily_video_limit: number;
  daily_cf_neurons_used?: number;
  daily_cf_neuron_limit?: number;
  daily_hf_gpu_seconds_used?: number;
  daily_hf_gpu_seconds_limit?: number;
  video_worker_busy: boolean;
  providers: AdminProviderStatusOut[];
}

export interface AdminUserRowOut {
  id: string;
  email: string;
  full_name: string | null;
  avatar_url: string | null;
  auth_provider: string;
  roles: string[];
  video_balance: number;
  video_daily_allowance: number;
  image_balance: number;
  image_daily_allowance: number;
  storage_used_bytes: number;
  total_jobs: number;
  last_login_at: string;
  created_at: string;
}

export interface AdminUserListResponse {
  items: AdminUserRowOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminJobRowOut {
  id: string;
  user_id: string;
  user_email: string;
  user_full_name: string | null;
  job_type: string;
  status: string;
  original_prompt: string;
  normalized_prompt: string | null;
  detected_language: string | null;
  provider_name: string | null;
  model_name: string | null;
  credit_cost: number;
  refunded: boolean;
  error_message: string | null;
  duration_ms: number | null;
  created_at: string;
  completed_at: string | null;
}

export interface AdminJobListResponse {
  items: AdminJobRowOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminCreditAdjustResponse {
  user_id: string;
  wallet_type: "video" | "image";
  amount_delta: number;
  balance_after: number;
  ledger_entry: CreditLedgerEntryOut;
}

export interface AdminSystemLimitsOut {
  daily_image_generation_limit: number;
  daily_video_generation_limit: number;
  daily_cf_neuron_limit?: number;
  daily_cf_neurons_used?: number;
  daily_hf_gpu_seconds_limit?: number;
  daily_hf_gpu_seconds_used?: number;
  per_user_storage_cap_bytes: number;
}

export interface AdminSettingsResponse {
  pricing: PricingItemOut[];
  limits: AdminSystemLimitsOut;
}

export interface AdminJobRefundResponse {
  job_id: string;
  status: string;
  refund_applied: boolean;
  user_balance_after: number;
}

async function parseAdminError(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as {
      detail?: string | Array<{ msg?: string; message?: string }>;
    };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
    if (Array.isArray(body.detail) && body.detail.length > 0) {
      return body.detail
        .map((item) => item.msg || item.message || JSON.stringify(item))
        .join("; ");
    }
  } catch {
    // Fallback to HTTP status
  }
  return `Admin request failed with HTTP ${res.status}`;
}

async function adminRequest<T>(
  path: string,
  accessToken: string,
  init: RequestInit = {},
): Promise<T> {
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${accessToken}`,
      ...(init.headers || {}),
    },
  });
  if (!res.ok) {
    throw new Error(await parseAdminError(res));
  }
  return (await res.json()) as T;
}

export async function fetchAdminOverview(accessToken: string): Promise<AdminOverviewResponse> {
  return adminRequest<AdminOverviewResponse>("/api/v1/admin/overview", accessToken);
}

export async function fetchAdminUsers(
  accessToken: string,
  params?: { q?: string; limit?: number; offset?: number },
): Promise<AdminUserListResponse> {
  const query = new URLSearchParams();
  if (params?.q) query.set("q", params.q);
  if (params?.limit) query.set("limit", String(params.limit));
  if (params?.offset) query.set("offset", String(params.offset));
  const qs = query.toString();
  return adminRequest<AdminUserListResponse>(
    `/api/v1/admin/users${qs ? `?${qs}` : ""}`,
    accessToken,
  );
}

export async function fetchAdminJobs(
  accessToken: string,
  params?: { status?: string; media_type?: string; limit?: number; offset?: number },
): Promise<AdminJobListResponse> {
  const query = new URLSearchParams();
  if (params?.status) query.set("status", params.status);
  if (params?.media_type) query.set("media_type", params.media_type);
  if (params?.limit) query.set("limit", String(params.limit));
  if (params?.offset) query.set("offset", String(params.offset));
  const qs = query.toString();
  return adminRequest<AdminJobListResponse>(
    `/api/v1/admin/jobs${qs ? `?${qs}` : ""}`,
    accessToken,
  );
}

export async function adjustUserCreditsAdmin(
  accessToken: string,
  userId: string,
  payload: {
    wallet_type: "video" | "image";
    amount_delta: number;
    reason: string;
  },
): Promise<AdminCreditAdjustResponse> {
  return adminRequest<AdminCreditAdjustResponse>(
    `/api/v1/admin/users/${userId}/credits`,
    accessToken,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

export async function refundJobAdmin(
  accessToken: string,
  jobId: string,
): Promise<AdminJobRefundResponse> {
  return adminRequest<AdminJobRefundResponse>(
    `/api/v1/admin/jobs/${jobId}/refund`,
    accessToken,
    { method: "POST" },
  );
}

export async function fetchAdminSettings(accessToken: string): Promise<AdminSettingsResponse> {
  return adminRequest<AdminSettingsResponse>("/api/v1/admin/settings", accessToken);
}

export async function updateAdminPricing(
  accessToken: string,
  settingKey: string,
  payload: { credit_cost?: number; is_active?: boolean },
): Promise<AdminSettingsResponse> {
  return adminRequest<AdminSettingsResponse>(
    `/api/v1/admin/pricing/${encodeURIComponent(settingKey)}`,
    accessToken,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

export async function updateAdminLimits(
  accessToken: string,
  payload: {
    daily_image_generation_limit?: number;
    daily_video_generation_limit?: number;
    daily_cf_neuron_limit?: number;
    daily_hf_gpu_seconds_limit?: number;
    per_user_storage_cap_bytes?: number;
  },
): Promise<AdminSettingsResponse> {
  return adminRequest<AdminSettingsResponse>("/api/v1/admin/limits", accessToken, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}
