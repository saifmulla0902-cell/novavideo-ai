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
  duration_seconds?: 4 | 6 | 8;
  resolution?: "480p" | "720p";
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
