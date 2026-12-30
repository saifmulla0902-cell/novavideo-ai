import { Navigate, Outlet, useLocation } from "react-router";
import { RefreshCw } from "lucide-react";
import { useAuth } from "../context/AuthContext";

export function ProtectedRoute() {
  const { session, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="flex min-h-[50vh] items-center justify-center">
        <div className="flex items-center gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/80 px-4 py-3 text-sm text-zinc-300">
          <RefreshCw className="h-4 w-4 animate-spin text-indigo-400" />
          <span>Verifying session...</span>
        </div>
      </div>
    );
  }

  if (!session) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  return <Outlet />;
}

export function AdminRoute() {
  const { session, userState, loading, syncing, authError } = useAuth();
  const location = useLocation();

  if (loading || (session && !userState && (syncing || !authError))) {
    return (
      <div className="flex min-h-[50vh] items-center justify-center">
        <div className="flex items-center gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/80 px-4 py-3 text-sm text-zinc-300">
          <RefreshCw className="h-4 w-4 animate-spin text-indigo-400" />
          <span>Verifying admin permissions...</span>
        </div>
      </div>
    );
  }

  if (!session) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  const isAdmin = userState?.roles.includes("admin") ?? false;
  if (!isAdmin) {
    return <Navigate to="/app/dashboard" replace />;
  }

  return <Outlet />;
}
