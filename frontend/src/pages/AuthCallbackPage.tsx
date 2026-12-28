import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { AlertCircle, RefreshCw } from "lucide-react";
import { BrandMark, SurfaceCard } from "../components/ui";
import { consumePostAuthRedirect, useAuth } from "../context/AuthContext";

export function AuthCallbackPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { session, loading, syncing, authError } = useAuth();
  const [oauthParamError, setOauthParamError] = useState<string | null>(null);

  useEffect(() => {
    const errDesc =
      searchParams.get("error_description") || searchParams.get("error") || null;
    if (errDesc) {
      setOauthParamError(errDesc);
    }
  }, [searchParams]);

  useEffect(() => {
    if (oauthParamError || loading || syncing) {
      return;
    }
    if (session) {
      const dest = consumePostAuthRedirect("/app/dashboard");
      navigate(dest, { replace: true });
    }
  }, [loading, navigate, oauthParamError, session, syncing]);

  const activeError = oauthParamError || authError;

  return (
    <div className="flex min-h-screen items-center justify-center bg-zinc-950 px-4 text-zinc-100">
      <SurfaceCard className="w-full max-w-md p-8 text-center">
        <div className="flex justify-center">
          <BrandMark />
        </div>

        {activeError ? (
          <div className="mt-6 space-y-4">
            <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl border border-rose-500/30 bg-rose-500/10 text-rose-400">
              <AlertCircle className="h-5 w-5" />
            </div>
            <h1 className="text-lg font-semibold text-zinc-50">Sign-in could not complete</h1>
            <p className="text-sm text-rose-300">{activeError}</p>
            <div className="flex justify-center gap-3 pt-2">
              <Link
                to="/login"
                className="rounded-xl bg-indigo-500 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-400"
              >
                Try Again
              </Link>
              <Link
                to="/"
                className="rounded-xl border border-zinc-800 bg-zinc-900 px-4 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
              >
                Back Home
              </Link>
            </div>
          </div>
        ) : (
          <div className="mt-6 space-y-3">
            <RefreshCw className="mx-auto h-6 w-6 animate-spin text-indigo-400" />
            <h1 className="text-base font-medium text-zinc-100">
              Completing Google Sign-In...
            </h1>
            <p className="text-xs text-zinc-400">
              Verifying JWT session and syncing your profile and wallets with FastAPI.
            </p>
            {!loading && !syncing && !session && (
              <div className="pt-3">
                <Link
                  to="/login"
                  className="text-xs text-indigo-400 underline hover:text-indigo-300"
                >
                  Return to Sign-In
                </Link>
              </div>
            )}
          </div>
        )}
      </SurfaceCard>
    </div>
  );
}
