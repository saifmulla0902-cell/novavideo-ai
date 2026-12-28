import { useEffect, useState } from "react";
import { BrowserRouter, Link, Route, Routes } from "react-router";
import { Activity, Film, RefreshCw, Server, ShieldCheck } from "lucide-react";

interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
}

interface ReadinessResponse {
  database_configured: boolean;
  supabase_auth_configured: boolean;
  image_provider_configured: boolean;
  video_provider_configured: boolean;
  provider_message: string;
}

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") || "http://127.0.0.1:8000";

function PhaseOneStatusPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  const fetchBackendStatus = async () => {
    setLoading(true);
    setError(null);
    try {
      const [healthRes, readyRes] = await Promise.all([
        fetch(`${API_BASE_URL}/api/v1/health`),
        fetch(`${API_BASE_URL}/api/v1/system/readiness`),
      ]);

      if (!healthRes.ok || !readyRes.ok) {
        throw new Error(`Backend responded with HTTP ${healthRes.status}/${readyRes.status}`);
      }

      const healthJson = (await healthRes.json()) as HealthResponse;
      const readyJson = (await readyRes.json()) as ReadinessResponse;
      setHealth(healthJson);
      setReadiness(readyJson);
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
    void fetchBackendStatus();
  }, []);

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="border-b border-zinc-800/80 bg-zinc-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-6 py-4">
          <Link to="/" className="flex items-center gap-2.5 font-semibold tracking-tight">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-zinc-800 text-indigo-400 ring-1 ring-zinc-700">
              <Film className="h-4 w-4" />
            </span>
            <span>NovaVideo AI</span>
          </Link>
          <span className="rounded-full border border-zinc-800 bg-zinc-900 px-3 py-1 text-xs text-zinc-400">
            Phase 1 Foundation
          </span>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-6 py-12">
        <div className="rounded-2xl border border-zinc-800 bg-zinc-900/60 p-8">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <p className="text-xs font-medium uppercase tracking-wider text-indigo-400">
                Zero-Cost AI SaaS Architecture
              </p>
              <h1 className="mt-2 text-2xl font-semibold tracking-tight text-zinc-50">
                Frontend &amp; Backend Separation Check
              </h1>
              <p className="mt-2 max-w-2xl text-sm text-zinc-400">
                Phase 1 initializes the standalone React + Vite + Tailwind CSS v4 frontend and
                FastAPI backend. Full UI pages come in Phase 2, and AI providers connect in Phases
                5–6.
              </p>
            </div>
            <button
              type="button"
              onClick={() => void fetchBackendStatus()}
              disabled={loading}
              className="inline-flex items-center gap-2 rounded-lg border border-zinc-700 bg-zinc-800 px-3.5 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Re-check API
            </button>
          </div>

          <div className="mt-8 grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-5">
              <div className="flex items-center gap-2 text-sm font-medium text-zinc-200">
                <Server className="h-4 w-4 text-indigo-400" />
                Backend Health ({API_BASE_URL})
              </div>
              {loading ? (
                <p className="mt-3 text-sm text-zinc-400">Checking /api/v1/health...</p>
              ) : error ? (
                <p className="mt-3 text-sm text-rose-400">{error}</p>
              ) : health ? (
                <dl className="mt-3 space-y-1.5 text-sm">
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
                    <dd className="text-zinc-200">{health.version}</dd>
                  </div>
                </dl>
              ) : null}
            </div>

            <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-5">
              <div className="flex items-center gap-2 text-sm font-medium text-zinc-200">
                <ShieldCheck className="h-4 w-4 text-indigo-400" />
                Provider &amp; Auth Readiness
              </div>
              {loading ? (
                <p className="mt-3 text-sm text-zinc-400">Checking /api/v1/system/readiness...</p>
              ) : readiness ? (
                <div className="mt-3 space-y-2 text-sm">
                  <p className="text-amber-300">{readiness.provider_message}</p>
                  <ul className="space-y-1 text-xs text-zinc-400">
                    <li>Supabase DB: {readiness.database_configured ? "Configured" : "Not configured"}</li>
                    <li>Supabase Auth: {readiness.supabase_auth_configured ? "Configured" : "Not configured"}</li>
                    <li>Image AI (CF Workers AI): {readiness.image_provider_configured ? "Configured" : "Not configured"}</li>
                    <li>Video AI (HF ZeroGPU): {readiness.video_provider_configured ? "Configured" : "Not configured"}</li>
                  </ul>
                </div>
              ) : (
                <p className="mt-3 text-sm text-zinc-500">
                  Start the backend server to inspect live readiness flags.
                </p>
              )}
            </div>
          </div>

          <div className="mt-6 flex items-center gap-2 text-xs text-zinc-500">
            <Activity className="h-3.5 w-3.5" />
            <span>No mock generation results are displayed. Zero-cost free tier architecture only.</span>
          </div>
        </div>
      </main>
    </div>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<PhaseOneStatusPage />} />
        <Route path="*" element={<PhaseOneStatusPage />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
