import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import {
  ArrowRight,
  Clock,
  Coins,
  Film,
  FolderKanban,
  HardDrive,
  Image,
  RefreshCw,
  Video,
} from "lucide-react";
import {
  EmptyStateCard,
  PageHeader,
  SurfaceCard,
  UserAvatar,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";
import {
  fetchCreditsBalance,
  fetchMediaList,
  type CreditsBalanceResponse,
  type MediaAssetOut,
} from "../lib/api";
import { fetchProjects, type ProjectOut } from "../lib/projectsApi";
import { formatBytes, formatCountdown } from "../lib/format";

export function DashboardPage() {
  const { session, userState, syncing, refreshUserState } = useAuth();
  const [balanceData, setBalanceData] = useState<CreditsBalanceResponse | null>(null);
  const [recentMedia, setRecentMedia] = useState<MediaAssetOut[]>([]);
  const [projectsList, setProjectsList] = useState<ProjectOut[]>([]);
  const [loadingCredits, setLoadingCredits] = useState(false);
  const [creditsError, setCreditsError] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const loadBalances = useCallback(async () => {
    if (!session?.access_token) return;
    setLoadingCredits(true);
    setCreditsError(null);
    try {
      const [data, mediaRes, projectsRes] = await Promise.all([
        fetchCreditsBalance(session.access_token),
        fetchMediaList(session.access_token, { limit: 4 }),
        fetchProjects(session.access_token),
      ]);
      setBalanceData(data);
      setRecentMedia(mediaRes.items);
      setProjectsList(projectsRes.items);
    } catch (err) {
      setCreditsError(err instanceof Error ? err.message : "Failed to load credit balances.");
    } finally {
      setLoadingCredits(false);
    }
  }, [session?.access_token]);

  useEffect(() => {
    if (session?.access_token && userState) {
      void loadBalances();
    }
  }, [loadBalances, session?.access_token, userState]);

  const handleSyncAll = async () => {
    await refreshUserState();
    await loadBalances();
  };

  const profile = userState?.profile ?? null;
  const videoWallet = balanceData?.video ?? userState?.wallets.video ?? null;
  const imageWallet = balanceData?.image ?? userState?.wallets.image ?? null;
  const dailyUsage = balanceData?.app_daily_usage ?? null;
  const defaultProject = userState?.default_project ?? null;

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Overview"
        title="Dashboard"
        description="Your authenticated profile, separate credit wallets, reset countdown, quick shortcuts, recent creations, and storage usage."
        actions={
          <button
            type="button"
            disabled={syncing || loadingCredits}
            onClick={() => void handleSyncAll()}
            className="inline-flex items-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-3.5 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncing || loadingCredits ? "animate-spin" : ""}`} />
            <span>Sync Balance</span>
          </button>
        }
      />

      {creditsError && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          {creditsError}
        </div>
      )}

      {/* User Profile + Wallets + Reset Countdown */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400">User Profile</span>
            <Link to="/app/profile" className="text-xs text-indigo-400 hover:text-indigo-300">
              Profile
            </Link>
          </div>
          <div className="mt-4 flex items-center gap-3">
            <UserAvatar
              src={profile?.avatar_url}
              name={profile?.full_name}
              email={profile?.email}
            />
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-zinc-100">
                {profile ? profile.full_name || profile.email : syncing ? "Syncing..." : "—"}
              </p>
              <p className="truncate text-xs text-zinc-400">{profile?.email ?? "—"}</p>
            </div>
          </div>
        </SurfaceCard>

        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400">Video Credits</span>
            <Coins className="h-4 w-4 text-indigo-400" />
          </div>
          <p className="mt-4 font-mono text-2xl font-semibold text-zinc-100">
            {videoWallet ? videoWallet.balance : "—"}
          </p>
          <p className="mt-1 text-xs text-zinc-500">
            {videoWallet
              ? `Daily allowance: ${videoWallet.daily_allowance} / 24h`
              : "Loading wallet..."}
          </p>
        </SurfaceCard>

        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400">Image Credits</span>
            <Coins className="h-4 w-4 text-indigo-400" />
          </div>
          <p className="mt-4 font-mono text-2xl font-semibold text-zinc-100">
            {imageWallet ? imageWallet.balance : "—"}
          </p>
          <p className="mt-1 text-xs text-zinc-500">
            {imageWallet
              ? `Daily allowance: ${imageWallet.daily_allowance} / 24h`
              : "Loading wallet..."}
          </p>
        </SurfaceCard>

        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400">Reset Countdown</span>
            <Clock className="h-4 w-4 text-indigo-400" />
          </div>
          <p className="mt-4 font-mono text-xl font-semibold text-zinc-100">
            {formatCountdown(videoWallet?.next_reset_at, nowMs)}
          </p>
          <p className="mt-1 text-xs text-zinc-500">
            Individual 24h cycle anchored at first signup
          </p>
        </SurfaceCard>
      </div>

      {/* Quick Creation Shortcuts */}
      <SurfaceCard className="p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-zinc-100">Quick Creation Shortcuts</h2>
            <p className="mt-1 text-xs text-zinc-400">
              Text-to-Video and Text-to-Image are live; Image-to-Image &amp; I2V unlock in Phase 7.
            </p>
          </div>
          <span className="rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2.5 py-0.5 text-[11px] font-medium text-indigo-300">
            Studios Live
          </span>
        </div>

        <div className="mt-5 grid gap-4 md:grid-cols-2">
          <Link
            to="/app/video-studio"
            className="group flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950/70 p-4 transition hover:border-zinc-700 hover:bg-zinc-900"
          >
            <div className="flex items-center gap-3.5">
              <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-zinc-800 bg-zinc-900 text-indigo-400">
                <Video className="h-5 w-5" />
              </span>
              <div>
                <p className="text-sm font-medium text-zinc-100">Open Video Studio</p>
                <p className="text-xs text-zinc-400">Text-to-Video &amp; Image-to-Video workspace</p>
              </div>
            </div>
            <ArrowRight className="h-4 w-4 text-zinc-500 transition group-hover:translate-x-0.5 group-hover:text-zinc-200" />
          </Link>

          <Link
            to="/app/image-studio"
            className="group flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950/70 p-4 transition hover:border-zinc-700 hover:bg-zinc-900"
          >
            <div className="flex items-center gap-3.5">
              <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-zinc-800 bg-zinc-900 text-indigo-400">
                <Image className="h-5 w-5" />
              </span>
              <div>
                <p className="text-sm font-medium text-zinc-100">Open Image Studio</p>
                <p className="text-xs text-zinc-400">Text-to-Image &amp; AI Image Editing workspace</p>
              </div>
            </div>
            <ArrowRight className="h-4 w-4 text-zinc-500 transition group-hover:translate-x-0.5 group-hover:text-zinc-200" />
          </Link>
        </div>
      </SurfaceCard>

      {/* Recent Creations + Projects */}
      <div className="grid gap-6 lg:grid-cols-2">
        <SurfaceCard className="p-6">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-base font-semibold text-zinc-100">Recent Creations</h2>
            <Link to="/app/creations" className="text-xs font-medium text-indigo-400 hover:text-indigo-300">
              View all
            </Link>
          </div>
          {recentMedia.length > 0 ? (
            <div className="grid grid-cols-2 gap-3">
              {recentMedia.map((item) => (
                <Link
                  key={item.id}
                  to="/app/creations"
                  className="group overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950/80 transition hover:border-zinc-700"
                >
                  <div className="aspect-square overflow-hidden bg-zinc-950">
                    {item.preview_url ? (
                      item.media_type === "video" ? (
                        <video
                          src={item.preview_url}
                          muted
                          playsInline
                          preload="metadata"
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <img
                          src={item.preview_url}
                          alt={item.prompt_snapshot}
                          className="h-full w-full object-cover transition duration-300 group-hover:scale-105"
                        />
                      )
                    ) : (
                      <div className="flex h-full items-center justify-center text-xs text-zinc-500">
                        <Image className="h-5 w-5" />
                      </div>
                    )}
                  </div>
                  <div className="p-2.5">
                    <p className="truncate text-[11px] font-medium text-zinc-200">
                      {item.prompt_snapshot}
                    </p>
                    <p className="mt-0.5 text-[10px] text-zinc-500">
                      {item.width}×{item.height} · {formatBytes(item.file_size_bytes)}
                    </p>
                  </div>
                </Link>
              ))}
            </div>
          ) : (
            <EmptyStateCard
              icon={Film}
              badge="Automatic Cloud Saving"
              title="No creations yet"
              description="Generated images and videos saved automatically to private cloud storage will appear here."
            />
          )}
        </SurfaceCard>

        <SurfaceCard className="p-6">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-base font-semibold text-zinc-100">Projects</h2>
            <Link to="/app/projects" className="text-xs font-medium text-indigo-400 hover:text-indigo-300">
              Manage projects
            </Link>
          </div>
          {projectsList.length > 0 ? (
            <div className="space-y-2.5">
              {projectsList.slice(0, 3).map((proj) => (
                <Link
                  key={proj.id}
                  to={`/app/projects?project=${proj.id}`}
                  className="flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5 transition hover:border-zinc-700 hover:bg-zinc-900"
                >
                  <div className="flex min-w-0 items-center gap-3">
                    <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-zinc-800 bg-zinc-900 text-indigo-400">
                      <FolderKanban className="h-4 w-4" />
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-zinc-100">{proj.title}</p>
                      <p className="text-xs text-zinc-400">
                        {proj.clip_count} {proj.clip_count === 1 ? "clip" : "clips"}
                        {proj.is_default ? " · Default" : ""}
                      </p>
                    </div>
                  </div>
                  <ArrowRight className="h-4 w-4 shrink-0 text-zinc-500" />
                </Link>
              ))}
              {projectsList.length > 3 && (
                <p className="text-xs text-zinc-500">
                  +{projectsList.length - 3} more projects in My Projects.
                </p>
              )}
            </div>
          ) : defaultProject ? (
            <Link
              to={`/app/projects?project=${defaultProject.id}`}
              className="flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950/70 p-4 transition hover:border-zinc-700 hover:bg-zinc-900"
            >
              <div className="flex items-center gap-3">
                <span className="flex h-9 w-9 items-center justify-center rounded-xl border border-zinc-800 bg-zinc-900 text-indigo-400">
                  <FolderKanban className="h-4 w-4" />
                </span>
                <div>
                  <p className="text-sm font-medium text-zinc-100">{defaultProject.title}</p>
                  <p className="text-xs text-zinc-400">Default workspace project</p>
                </div>
              </div>
              <ArrowRight className="h-4 w-4 text-zinc-500" />
            </Link>
          ) : (
            <EmptyStateCard
              icon={FolderKanban}
              badge="Projects"
              title="Loading projects"
              description='Your "My First Project" workspace is initialized on first sync.'
            />
          )}
        </SurfaceCard>
      </div>

      {/* Usage Information */}
      <SurfaceCard className="p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <HardDrive className="h-4 w-4 text-indigo-400" />
            <h2 className="text-base font-semibold text-zinc-100">Usage Information</h2>
          </div>
          <Link to="/app/credits" className="text-xs font-medium text-indigo-400 hover:text-indigo-300">
            View credit ledger &amp; pricing
          </Link>
        </div>

        <div className="mt-4 grid gap-4 sm:grid-cols-3">
          <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
            <p className="text-xs text-zinc-400">Private Storage Used</p>
            <p className="mt-1.5 font-mono text-lg font-medium text-zinc-200">
              {profile ? `${formatBytes(profile.storage_used_bytes)} / 50 MB` : "— / 50 MB"}
            </p>
            <p className="mt-1 text-[11px] text-zinc-500">Per-user cap protecting 1 GB free bucket</p>
          </div>
          <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
            <p className="text-xs text-zinc-400">App Daily Image Quota</p>
            <p className="mt-1.5 font-mono text-lg font-medium text-zinc-200">
              {dailyUsage ? `${dailyUsage.image_used} / ${dailyUsage.image_limit}` : "—"}
            </p>
            <p className="mt-1 text-[11px] text-zinc-500">Backend limit in system_settings</p>
          </div>
          <div className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-4">
            <p className="text-xs text-zinc-400">App Daily Video Quota</p>
            <p className="mt-1.5 font-mono text-lg font-medium text-zinc-200">
              {dailyUsage ? `${dailyUsage.video_used} / ${dailyUsage.video_limit}` : "—"}
            </p>
            <p className="mt-1 text-[11px] text-zinc-500">Protects free ZeroGPU daily pool</p>
          </div>
        </div>
      </SurfaceCard>
    </div>
  );
}
