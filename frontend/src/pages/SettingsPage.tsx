import { useEffect, useState } from "react";
import { Activity, Globe, HardDrive, RefreshCw, Server, Shield, ShieldCheck } from "lucide-react";
import {
  API_BASE_URL,
  fetchBackendDiagnostics,
  type HealthResponse,
  type ReadinessResponse,
} from "../lib/api";
import { PageHeader, SurfaceCard } from "../components/ui";

export function SettingsPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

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

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="System & Workspace"
        title="Settings"
        description="Inspect live FastAPI backend health and provider configuration readiness, plus upcoming workspace preferences."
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
