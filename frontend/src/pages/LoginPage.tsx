import { useEffect } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { AlertCircle, ArrowLeft, LogIn, ShieldCheck } from "lucide-react";
import { BrandMark, SurfaceCard } from "../components/ui";
import { useAuth } from "../context/AuthContext";

interface LocationState {
  from?: string;
}

export function LoginPage() {
  const { session, loading, authError, isSupabaseConfigured, signInWithGoogle, clearAuthError } =
    useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const state = (location.state as LocationState | null) ?? null;
  const targetPath = state?.from || "/app/dashboard";

  useEffect(() => {
    if (!loading && session) {
      navigate(targetPath, { replace: true });
    }
  }, [loading, navigate, session, targetPath]);

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-zinc-950 px-4 py-10 text-zinc-100">
      <SurfaceCard className="w-full max-w-md p-8">
        <div className="flex items-center justify-between">
          <Link to="/" className="transition hover:opacity-90">
            <BrandMark />
          </Link>
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 text-xs text-zinc-400 transition hover:text-zinc-100"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Home
          </Link>
        </div>

        <h1 className="mt-7 text-2xl font-semibold tracking-tight text-zinc-50">
          Sign in to NovaVideo AI
        </h1>
        <p className="mt-2 text-sm text-zinc-400">
          Continue with Google to initialize your profile, 20 daily video credits, and 20 daily
          image credits.
        </p>

        {!isSupabaseConfigured && (
          <div className="mt-5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-xs text-amber-200">
            Supabase Auth is not configured yet. Add{" "}
            <code className="font-mono">VITE_SUPABASE_URL</code> and{" "}
            <code className="font-mono">VITE_SUPABASE_PUBLISHABLE_KEY</code> to{" "}
            <code className="font-mono">frontend/.env</code>.
          </div>
        )}

        {authError && (
          <div className="mt-5 flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-xs text-rose-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <div className="flex-1">
              <p>{authError}</p>
              <button
                type="button"
                onClick={clearAuthError}
                className="mt-1.5 text-[11px] underline hover:text-white"
              >
                Dismiss
              </button>
            </div>
          </div>
        )}

        <button
          type="button"
          disabled={!isSupabaseConfigured || loading}
          onClick={() => void signInWithGoogle(targetPath)}
          className="mt-6 flex w-full items-center justify-center gap-2.5 rounded-xl bg-indigo-500 px-5 py-3 text-sm font-semibold text-white transition hover:bg-indigo-400 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <LogIn className="h-4 w-4" />
          <span>Sign in with Google</span>
        </button>

        <div className="mt-6 flex items-start gap-2.5 rounded-xl border border-zinc-800/80 bg-zinc-950/70 p-3.5 text-xs text-zinc-400">
          <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
          <span>
            Credits are allocated on first signup only and never reset early on subsequent logins.
          </span>
        </div>

        <div className="mt-5 text-center text-xs text-zinc-500">
          <Link to="/app/settings" className="hover:text-zinc-300">
            Check backend readiness in Settings
          </Link>
        </div>
      </SurfaceCard>
    </div>
  );
}
