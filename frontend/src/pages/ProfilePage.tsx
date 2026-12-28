import { useNavigate } from "react-router";
import { LogOut, RefreshCw, ShieldCheck } from "lucide-react";
import { ComingSoonBadge, PageHeader, SurfaceCard, UserAvatar } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { formatTimestamp } from "../lib/format";

export function ProfilePage() {
  const { session, userState, syncing, signOut, refreshUserState } = useAuth();
  const navigate = useNavigate();

  const profile = userState?.profile ?? null;

  const handleLogout = async () => {
    await signOut();
    navigate("/login", { replace: true });
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Account"
        title="Profile"
        description="Your verified Google OAuth identity, profile picture, role assignments, and 24-hour wallet cycle anchor."
        actions={
          <button
            type="button"
            disabled={syncing}
            onClick={() => void refreshUserState()}
            className="inline-flex items-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-3.5 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
            <span>Refresh Profile</span>
          </button>
        }
      />

      <div className="grid gap-6 lg:grid-cols-12">
        <SurfaceCard className="p-6 lg:col-span-5">
          <div className="flex items-center gap-4">
            <UserAvatar
              size="lg"
              src={profile?.avatar_url}
              name={profile?.full_name}
              email={profile?.email ?? session?.user.email}
            />
            <div className="min-w-0">
              <h2 className="truncate text-base font-semibold text-zinc-100">
                {profile?.full_name || session?.user.email || "Authenticated User"}
              </h2>
              <p className="mt-0.5 truncate text-xs text-zinc-400">
                {profile?.email ?? session?.user.email ?? "—"}
              </p>
              <div className="mt-2">
                <ComingSoonBadge label="Google OAuth Verified" />
              </div>
            </div>
          </div>

          <div className="mt-6 flex flex-wrap gap-3">
            <button
              type="button"
              onClick={() => void handleLogout()}
              className="inline-flex items-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-4 py-2.5 text-sm font-medium text-zinc-100 transition hover:bg-zinc-700"
            >
              <LogOut className="h-4 w-4" />
              <span>Log out</span>
            </button>
          </div>
        </SurfaceCard>

        <SurfaceCard className="p-6 lg:col-span-7">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-zinc-100">Verified Backend Profile</h2>
            <span className="text-xs text-zinc-500">GET /api/v1/auth/me</span>
          </div>

          <dl className="mt-4 divide-y divide-zinc-800/80 text-sm">
            <div className="flex justify-between gap-4 py-3">
              <dt className="text-zinc-400">Display Name</dt>
              <dd className="text-right text-zinc-200">{profile?.full_name || "—"}</dd>
            </div>
            <div className="flex justify-between gap-4 py-3">
              <dt className="text-zinc-400">Email</dt>
              <dd className="text-right font-mono text-xs text-zinc-200">
                {profile?.email || session?.user.email || "—"}
              </dd>
            </div>
            <div className="flex justify-between gap-4 py-3">
              <dt className="text-zinc-400">Auth Provider</dt>
              <dd className="capitalize text-zinc-200">{profile?.auth_provider || "google"}</dd>
            </div>
            <div className="flex justify-between gap-4 py-3">
              <dt className="text-zinc-400">Role</dt>
              <dd className="font-mono text-zinc-200">{userState?.roles.join(", ") || "—"}</dd>
            </div>
            <div className="flex justify-between gap-4 py-3">
              <dt className="text-zinc-400">24h Cycle Anchor</dt>
              <dd className="text-right font-mono text-xs text-zinc-300">
                {formatTimestamp(profile?.signup_cycle_anchor)}
              </dd>
            </div>
            <div className="flex justify-between gap-4 py-3">
              <dt className="text-zinc-400">Last Login</dt>
              <dd className="text-right font-mono text-xs text-zinc-300">
                {formatTimestamp(profile?.last_login_at)}
              </dd>
            </div>
          </dl>

          <p className="mt-4 flex items-center gap-2 text-xs text-zinc-400">
            <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-400" />
            <span>
              User ID is derived strictly from the verified Supabase JWT and isolated via PostgreSQL
              Row Level Security.
            </span>
          </p>
        </SurfaceCard>
      </div>
    </div>
  );
}
