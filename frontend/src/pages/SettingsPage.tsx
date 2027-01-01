import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  ExternalLink,
  Globe,
  HardDrive,
  KeyRound,
  RefreshCw,
  Server,
  Shield,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import {
  API_BASE_URL,
  deleteHFToken,
  fetchBackendDiagnostics,
  fetchHFTokenStatus,
  saveHFToken,
  type HealthResponse,
  type HFTokenStatusResponse,
  type ReadinessResponse,
} from "../lib/api";
import { PageHeader, SurfaceCard } from "../components/ui";

export function SettingsPage() {
  const { session, loading: authLoading } = useAuth();
  const accessToken = session?.access_token ?? null;

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  const [hfStatus, setHfStatus] = useState<HFTokenStatusResponse | null>(null);
  const [hfLoading, setHfLoading] = useState<boolean>(false);
  const [hfSaving, setHfSaving] = useState<boolean>(false);
  const [hfDeleting, setHfDeleting] = useState<boolean>(false);
  const [hfTokenInput, setHfTokenInput] = useState<string>("");
  const [hfMessage, setHfMessage] = useState<string | null>(null);
  const [hfError, setHfError] = useState<string | null>(null);

  const loadHFStatus = useCallback(async () => {
    if (!accessToken) {
      setHfStatus(null);
      return;
    }
    setHfLoading(true);
    setHfError(null);
    try {
      const status = await fetchHFTokenStatus(accessToken);
      setHfStatus(status);
    } catch (err) {
      setHfError(err instanceof Error ? err.message : "Could not load token status.");
    } finally {
      setHfLoading(false);
    }
  }, [accessToken]);

  const loadDiagnostics = async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await fetchBackendDiagnostics();
      setHealth(result.health);
      setReadiness(result.readiness);
    } catch (err) {
      setHealth(null);
      setReadiness(null);
      setError(
        err instanceof Error
          ? err.message
          : "Unable to reach FastAPI backend. Start uvicorn on port 8000.",
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadDiagnostics();
  }, []);

  useEffect(() => {
    if (!authLoading) {
      void loadHFStatus();
    }
  }, [authLoading, loadHFStatus]);

  const handleSaveHFToken = async (e: FormEvent) => {
    e.preventDefault();
    if (!accessToken) return;
    const trimmed = hfTokenInput.trim();
    if (!trimmed) {
      setHfError("Paste a Hugging Face Read token starting with 'hf_'.");
      return;
    }
    setHfSaving(true);
    setHfError(null);
    setHfMessage(null);
    try {
      const updated = await saveHFToken(accessToken, trimmed);
      setHfStatus(updated);
      setHfTokenInput("");
      setHfMessage(
        "Personal Hugging Face token encrypted and saved. Future Video Studio jobs will use your token.",
      );
    } catch (err) {
      setHfError(err instanceof Error ? err.message : "Could not save token.");
    } finally {
      setHfSaving(false);
    }
  };

  const handleDeleteHFToken = async () => {
    if (!accessToken) return;
    setHfDeleting(true);
    setHfError(null);
    setHfMessage(null);
    try {
      const updated = await deleteHFToken(accessToken);
      setHfStatus(updated);
      setHfTokenInput("");
      setHfMessage(
        "Personal Hugging Face token removed. Video Studio will use the app default quota.",
      );
    } catch (err) {
      setHfError(err instanceof Error ? err.message : "Could not delete token.");
    } finally {
      setHfDeleting(false);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="System & Workspace"
        title="Settings"
        description="Manage your optional personal Hugging Face token (BYOK) and inspect live FastAPI backend health and provider readiness."
        actions={
          <button
            type="button"
            onClick={() => void loadDiagnostics()}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-4 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            <span>Re-check API</span>
          </button>
        }
      />

      {/* Personal Hugging Face Token (Optional BYOK) */}
      <SurfaceCard className="p-6">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800/80 pb-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
            <KeyRound className="h-4 w-4 text-indigo-400" />
            <span>Personal Hugging Face Token (Optional BYOK)</span>
          </div>
          {accessToken ? (
            hfLoading ? (
              <span className="rounded-full border border-zinc-700 bg-zinc-900 px-2.5 py-0.5 text-[11px] text-zinc-400">
                Checking...
              </span>
            ) : hfStatus?.has_hf_token ? (
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                <CheckCircle2 className="h-3 w-3" />
                <span>Saved (Encrypted)</span>
              </span>
            ) : (
              <span className="rounded-full border border-zinc-700 bg-zinc-900 px-2.5 py-0.5 text-[11px] text-zinc-400">
                Using App Default
              </span>
            )
          ) : (
            <span className="rounded-full border border-zinc-700 bg-zinc-900 px-2.5 py-0.5 text-[11px] text-zinc-400">
              Sign in required
            </span>
          )}
        </div>

        <div className="mt-4 space-y-4">
          <p className="text-xs leading-relaxed text-zinc-400">
            Save your own free Hugging Face{" "}
            <strong className="text-zinc-200">Read</strong> access token so your Video Studio jobs
            run on your own ZeroGPU quota instead of the shared app GPU budget. Your token is
            encrypted on the backend, never sent back to your browser or logged, and only used for
            your own video jobs.
          </p>

          {!accessToken ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-4 text-xs text-zinc-300">
              <span>Sign in to save or delete your personal Hugging Face token.</span>
              <Link
                to="/login"
                className="rounded-lg bg-indigo-500 px-3 py-1.5 font-medium text-white transition hover:bg-indigo-400"
              >
                Sign in
              </Link>
            </div>
          ) : (
            <>
              {hfStatus && !hfStatus.encryption_configured && (
                <div className="flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                  <span>
                    Server encryption (<code className="font-mono">BYOK_ENCRYPTION_KEY</code>) is
                    not configured yet. Ask the app administrator to configure it before saving
                    personal tokens.
                  </span>
                </div>
              )}

              {hfError && (
                <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                  <span>{hfError}</span>
                </div>
              )}

              {hfMessage && (
                <div className="flex items-start gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-200">
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                  <span>{hfMessage}</span>
                </div>
              )}

              <form onSubmit={(e) => void handleSaveHFToken(e)} className="space-y-3">
                <div>
                  <label htmlFor="byok-hf-token" className="mb-1.5 block text-xs font-medium text-zinc-300">
                    {hfStatus?.has_hf_token
                      ? "Replace Personal Hugging Face Read Token"
                      : "Hugging Face Read Token (hf_...)"}
                  </label>
                  <div className="flex flex-col gap-2 sm:flex-row">
                    <input
                      id="byok-hf-token"
                      type="password"
                      value={hfTokenInput}
                      onChange={(e) => setHfTokenInput(e.target.value)}
                      autoComplete="off"
                      spellCheck={false}
                      placeholder={
                        hfStatus?.has_hf_token
                          ? "Enter a new hf_... Read token to replace your saved key"
                          : "hf_your_read_token_here"
                      }
                      className="flex-1 rounded-xl border border-zinc-800 bg-zinc-950/80 px-3.5 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-indigo-500/60 focus:outline-none"
                    />
                    <button
                      type="submit"
                      disabled={
                        hfSaving ||
                        hfDeleting ||
                        !hfTokenInput.trim() ||
                        hfStatus?.encryption_configured === false
                      }
                      className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-indigo-500 px-4 py-2 text-xs font-medium text-white transition hover:bg-indigo-400 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <KeyRound className="h-3.5 w-3.5" />
                      <span>{hfSaving ? "Saving..." : hfStatus?.has_hf_token ? "Update Token" : "Save Token"}</span>
                    </button>
                    {hfStatus?.has_hf_token && (
                      <button
                        type="button"
                        disabled={hfDeleting || hfSaving}
                        onClick={() => void handleDeleteHFToken()}
                        className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2 text-xs font-medium text-rose-300 transition hover:bg-rose-500/20 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        <span>{hfDeleting ? "Removing..." : "Delete Token"}</span>
                      </button>
                    )}
                  </div>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-500">
                  <span>
                    If your personal quota runs out or the token is invalid, the job stops, refunds
                    credits once, and never falls back to the app token.
                  </span>
                  <a
                    href="https://huggingface.co/settings/tokens"
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-indigo-400 hover:text-indigo-300"
                  >
                    <span>Create Read token on Hugging Face</span>
                    <ExternalLink className="h-3 w-3" />
                  </a>
                </div>
              </form>
            </>
          )}
        </div>
      </SurfaceCard>

      {/* Live Backend Health & Provider Readiness */}
      <SurfaceCard className="p-6">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800/80 pb-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
            <Activity className="h-4 w-4 text-emerald-400" />
            <span>Live Backend Health &amp; Provider Readiness</span>
          </div>
          <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
            Live check
          </span>
        </div>

        <div className="mt-5 grid gap-4 md:grid-cols-2">
          <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-5">
            <div className="flex items-center gap-2 text-sm font-medium text-zinc-200">
              <Server className="h-4 w-4 text-indigo-400" />
              <span>Backend Health ({API_BASE_URL})</span>
            </div>
            {loading ? (
              <p className="mt-3 text-sm text-zinc-400">Checking /api/v1/health...</p>
            ) : error ? (
              <p className="mt-3 text-sm text-rose-400">{error}</p>
            ) : health ? (
              <dl className="mt-3 space-y-2 text-sm">
                <div className="flex justify-between">
                  <dt className="text-zinc-400">Status</dt>
                  <dd className="font-medium text-emerald-400">{health.status}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-zinc-400">Service</dt>
                  <dd className="text-zinc-200">{health.service}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-zinc-400">Version</dt>
                  <dd className="font-mono text-zinc-200">{health.version}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-zinc-400">Environment</dt>
                  <dd className="font-mono text-zinc-200">{health.environment}</dd>
                </div>
              </dl>
            ) : null}
          </div>

          <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-5">
            <div className="flex items-center gap-2 text-sm font-medium text-zinc-200">
              <ShieldCheck className="h-4 w-4 text-indigo-400" />
              <span>Provider &amp; Auth Readiness</span>
            </div>
            {loading ? (
              <p className="mt-3 text-sm text-zinc-400">Checking /api/v1/system/readiness...</p>
            ) : readiness ? (
              <div className="mt-3 space-y-2.5 text-sm">
                <p
                  className={
                    readiness.image_provider_configured && readiness.video_provider_configured
                      ? "text-emerald-300"
                      : "text-amber-300"
                  }
                >
                  {readiness.provider_message}
                </p>
                <ul className="space-y-1.5 text-xs text-zinc-400">
                  <li className="flex justify-between">
                    <span>Supabase DB</span>
                    <span className="text-zinc-200">
                      {readiness.database_configured ? "Configured" : "Not configured"}
                    </span>
                  </li>
                  <li className="flex justify-between">
                    <span>Supabase Auth</span>
                    <span className="text-zinc-200">
                      {readiness.supabase_auth_configured ? "Configured" : "Not configured"}
                    </span>
                  </li>
                  <li className="flex justify-between">
                    <span>Image AI (Cloudflare Workers AI)</span>
                    <span className="text-zinc-200">
                      {readiness.image_provider_configured ? "Configured" : "Not configured"}
                    </span>
                  </li>
                  <li className="flex justify-between">
                    <span>Video AI (Hugging Face ZeroGPU)</span>
                    <span className="text-zinc-200">
                      {readiness.video_provider_configured ? "Configured" : "Not configured"}
                    </span>
                  </li>
                </ul>
              </div>
            ) : (
              <p className="mt-3 text-sm text-zinc-500">
                Start the backend server to inspect live readiness flags.
              </p>
            )}
          </div>
        </div>
      </SurfaceCard>

      {/* Active Workspace Guardrails */}
      <div className="grid gap-4 md:grid-cols-3">
        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-2 text-sm font-medium text-zinc-100">
              <Globe className="h-4 w-4 text-indigo-400" />
              Prompt Language
            </span>
            <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
              Active
            </span>
          </div>
          <p className="mt-2 text-xs text-zinc-400">
            Automatic language detection (English, Hindi, Hinglish, and 16+ languages) with
            action-preserving internal English normalization.
          </p>
        </SurfaceCard>

        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-2 text-sm font-medium text-zinc-100">
              <HardDrive className="h-4 w-4 text-indigo-400" />
              Storage Quota
            </span>
            <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
              Active
            </span>
          </div>
          <p className="mt-2 text-xs text-zinc-400">
            Private cloud media saved via signed URLs (50 MB per-user cap protecting the 1 GB
            Supabase Free bucket).
          </p>
        </SurfaceCard>

        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-2 text-sm font-medium text-zinc-100">
              <Shield className="h-4 w-4 text-indigo-400" />
              Safety &amp; Moderation
            </span>
            <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
              Active
            </span>
          </div>
          <p className="mt-2 text-xs text-zinc-400">
            Fail-closed text and uploaded-image moderation runs before credits are deducted.
          </p>
        </SurfaceCard>
      </div>
    </div>
  );
}
