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
