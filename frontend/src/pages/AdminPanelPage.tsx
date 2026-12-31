import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  Check,
  Coins,
  HardDrive,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Server,
  Shield,
  SlidersHorizontal,
  Users,
  X,
} from "lucide-react";
import { PageHeader, SurfaceCard, UserAvatar } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import {
  adjustUserCreditsAdmin,
  fetchAdminJobs,
  fetchAdminOverview,
  fetchAdminSettings,
  fetchAdminUsers,
  refundJobAdmin,
  updateAdminLimits,
  updateAdminPricing,
  type AdminJobRowOut,
  type AdminOverviewResponse,
  type AdminSettingsResponse,
  type AdminUserRowOut,
} from "../lib/adminApi";
import { formatBytes, formatTimestamp } from "../lib/format";

type AdminTab = "overview" | "users" | "jobs" | "settings";

export function AdminPanelPage() {
  const { session, refreshUserState } = useAuth();
  const accessToken = session?.access_token;

  const [activeTab, setActiveTab] = useState<AdminTab>("overview");
  const [loading, setLoading] = useState(false);
  const [busyAction, setBusyAction] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);

  const [overview, setOverview] = useState<AdminOverviewResponse | null>(null);
  const [users, setUsers] = useState<AdminUserRowOut[]>([]);
  const [usersTotal, setUsersTotal] = useState(0);
  const [userSearch, setUserSearch] = useState("");

  const [jobs, setJobs] = useState<AdminJobRowOut[]>([]);
  const [jobsTotal, setJobsTotal] = useState(0);
  const [jobStatusFilter, setJobStatusFilter] = useState("all");
  const [jobTypeFilter, setJobTypeFilter] = useState("all");

  const [settingsData, setSettingsData] = useState<AdminSettingsResponse | null>(null);
  const [pricingDrafts, setPricingDrafts] = useState<
    Record<string, { credit_cost: string; is_active: boolean }>
  >({});
  const [dailyImageLimitInput, setDailyImageLimitInput] = useState("100");
  const [dailyVideoLimitInput, setDailyVideoLimitInput] = useState("5");
  const [dailyCfNeuronLimitInput, setDailyCfNeuronLimitInput] = useState("9500");
  const [dailyHfGpuSecondsLimitInput, setDailyHfGpuSecondsLimitInput] = useState("300");
  const [storageCapMbInput, setStorageCapMbInput] = useState("50");

  // Credit adjustment modal state
  const [adjustTarget, setAdjustTarget] = useState<AdminUserRowOut | null>(null);
  const [adjustWalletType, setAdjustWalletType] = useState<"video" | "image">("video");
  const [adjustDelta, setAdjustDelta] = useState("10");
  const [adjustReason, setAdjustReason] = useState("");

  const syncSettingsDrafts = (data: AdminSettingsResponse) => {
    setSettingsData(data);
    const nextPricing: Record<string, { credit_cost: string; is_active: boolean }> = {};
    for (const item of data.pricing) {
      nextPricing[item.setting_key] = {
        credit_cost: String(item.credit_cost),
        is_active: item.is_active,
      };
    }
    setPricingDrafts(nextPricing);
    setDailyImageLimitInput(String(data.limits.daily_image_generation_limit));
    setDailyVideoLimitInput(String(data.limits.daily_video_generation_limit));
    setDailyCfNeuronLimitInput(String(data.limits.daily_cf_neuron_limit ?? 9500));
    setDailyHfGpuSecondsLimitInput(String(data.limits.daily_hf_gpu_seconds_limit ?? 300));
    setStorageCapMbInput(
      String(Math.max(1, Math.round(data.limits.per_user_storage_cap_bytes / (1024 * 1024)))),
    );
  };

  const loadAllAdminData = useCallback(async () => {
    if (!accessToken) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const [ovRes, usersRes, jobsRes, settingsRes] = await Promise.all([
        fetchAdminOverview(accessToken),
        fetchAdminUsers(accessToken, { q: userSearch.trim() || undefined, limit: 50 }),
        fetchAdminJobs(accessToken, {
          status: jobStatusFilter,
          media_type: jobTypeFilter,
          limit: 50,
        }),
        fetchAdminSettings(accessToken),
      ]);
      setOverview(ovRes);
      setUsers(usersRes.items);
      setUsersTotal(usersRes.total);
      setJobs(jobsRes.items);
      setJobsTotal(jobsRes.total);
      syncSettingsDrafts(settingsRes);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load admin telemetry.");
    } finally {
      setLoading(false);
    }
  }, [accessToken, jobStatusFilter, jobTypeFilter, userSearch]);

  useEffect(() => {
    void loadAllAdminData();
  }, [loadAllAdminData]);

  const handleAdjustCreditsSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!accessToken || !adjustTarget) return;

    const deltaNum = Number(adjustDelta);
    if (!Number.isInteger(deltaNum) || deltaNum === 0) {
      setErrorMsg("Credit delta must be a non-zero whole integer (e.g. 10 or -5).");
      return;
    }
    if (adjustReason.trim().length < 3) {
      setErrorMsg("Enter a reason of at least 3 characters for the ledger audit trail.");
      return;
    }

    setBusyAction(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const res = await adjustUserCreditsAdmin(accessToken, adjustTarget.id, {
        wallet_type: adjustWalletType,
        amount_delta: deltaNum,
        reason: adjustReason.trim(),
      });
      setNoticeMsg(
        `Adjusted ${adjustTarget.email} ${res.wallet_type} credits by ${deltaNum > 0 ? `+${deltaNum}` : deltaNum} (new balance: ${res.balance_after}, logged in credit_ledger).`,
      );
      setAdjustTarget(null);
      setAdjustReason("");
      await loadAllAdminData();
      await refreshUserState();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not adjust user credits.");
    } finally {
      setBusyAction(false);
    }
  };

  const handleManualRefundJob = async (job: AdminJobRowOut) => {
    if (!accessToken) return;
    setBusyAction(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const res = await refundJobAdmin(accessToken, job.id);
      setNoticeMsg(
        res.refund_applied
          ? `Refunded ${job.credit_cost} credits for job ${job.id} (${job.user_email}). Balance after: ${res.user_balance_after}.`
          : `Job ${job.id} was already refunded (balance: ${res.user_balance_after}).`,
      );
      await loadAllAdminData();
      await refreshUserState();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to issue job refund.");
    } finally {
      setBusyAction(false);
    }
  };

  const handleSavePricingRow = async (settingKey: string) => {
    if (!accessToken) return;
    const draft = pricingDrafts[settingKey];
    if (!draft) return;

    const parsedCost = Number(draft.credit_cost);
    if (!Number.isInteger(parsedCost) || parsedCost < 0) {
      setErrorMsg("Credit cost must be 0 or a positive integer.");
      return;
    }

    setBusyAction(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const updated = await updateAdminPricing(accessToken, settingKey, {
        credit_cost: parsedCost,
        is_active: draft.is_active,
      });
      syncSettingsDrafts(updated);
      setNoticeMsg(`Updated pricing rule "${settingKey}" (${parsedCost} credits).`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not update pricing setting.");
    } finally {
      setBusyAction(false);
    }
  };

  const handleSaveSystemLimits = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!accessToken) return;

    const imgLimit = Number(dailyImageLimitInput);
    const vidLimit = Number(dailyVideoLimitInput);
    const cfNeuronLimit = Number(dailyCfNeuronLimitInput);
    const hfGpuSecondsLimit = Number(dailyHfGpuSecondsLimitInput);
    const capMb = Number(storageCapMbInput);

    if (!Number.isInteger(imgLimit) || imgLimit < 0) {
      setErrorMsg("Daily image limit must be a non-negative integer.");
      return;
    }
    if (!Number.isInteger(vidLimit) || vidLimit < 0) {
      setErrorMsg("Daily video limit must be a non-negative integer.");
      return;
    }
    if (!Number.isInteger(cfNeuronLimit) || cfNeuronLimit < 0 || cfNeuronLimit > 10000) {
      setErrorMsg("Daily Cloudflare neuron limit must be an integer between 0 and 10,000.");
      return;
    }
    if (!Number.isInteger(hfGpuSecondsLimit) || hfGpuSecondsLimit < 0 || hfGpuSecondsLimit > 3600) {
      setErrorMsg("Daily ZeroGPU seconds limit must be an integer between 0 and 3600.");
      return;
    }
    if (Number.isNaN(capMb) || capMb < 1 || capMb > 1024) {
      setErrorMsg("Per-user storage cap must be between 1 MB and 1024 MB.");
      return;
    }

    setBusyAction(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const updated = await updateAdminLimits(accessToken, {
        daily_image_generation_limit: imgLimit,
        daily_video_generation_limit: vidLimit,
        daily_cf_neuron_limit: cfNeuronLimit,
        daily_hf_gpu_seconds_limit: hfGpuSecondsLimit,
        per_user_storage_cap_bytes: Math.round(capMb * 1024 * 1024),
      });
      syncSettingsDrafts(updated);
      setNoticeMsg("Saved updated daily limits and per-user storage cap.");
      await loadAllAdminData();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not save system limits.");
    } finally {
      setBusyAction(false);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration"
        title="Admin Panel"
        description="Live database telemetry, user wallets & audited credit adjustments, generation job monitor, pricing rules, and free-tier daily quota controls."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-300">
              <Shield className="h-3.5 w-3.5" />
              <span>Admin Verified</span>
            </span>
            <button
              type="button"
              disabled={loading}
              onClick={() => void loadAllAdminData()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-100 hover:bg-zinc-700 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              <span>Refresh</span>
            </button>
          </div>
        }
      />

      {errorMsg && (
        <div className="flex items-start gap-2.5 rounded-2xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <span>{errorMsg}</span>
        </div>
      )}

      {noticeMsg && (
        <div className="flex items-center justify-between gap-2.5 rounded-2xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200">
          <span className="inline-flex items-center gap-2">
            <Check className="h-4 w-4 shrink-0 text-emerald-400" />
            <span>{noticeMsg}</span>
          </span>
          <button
            type="button"
            onClick={() => setNoticeMsg(null)}
            className="rounded-md p-1 text-emerald-300/80 hover:bg-emerald-500/20"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Navigation Tabs */}
      <div className="flex flex-wrap gap-1.5 rounded-2xl border border-zinc-800 bg-zinc-900/70 p-1.5">
        {(
          [
            { id: "overview", label: "Overview & Providers", icon: Server },
            { id: "users", label: `Users & Credits (${usersTotal})`, icon: Users },
            { id: "jobs", label: `Jobs Monitor (${jobsTotal})`, icon: Activity },
            { id: "settings", label: "Pricing & Limits", icon: SlidersHorizontal },
          ] as const
        ).map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-medium transition ${
                active
                  ? "bg-zinc-800 text-zinc-50 shadow-xs"
                  : "text-zinc-400 hover:text-zinc-100"
              }`}
            >
              <Icon className="h-3.5 w-3.5 text-indigo-400" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* TAB 1: OVERVIEW & PROVIDERS */}
      {activeTab === "overview" && (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <SurfaceCard className="p-5">
              <div className="flex items-center justify-between text-xs font-medium text-zinc-400">
                <span>Total Users</span>
                <Users className="h-4 w-4 text-indigo-400" />
              </div>
              <p className="mt-3 font-mono text-2xl font-semibold text-zinc-100">
                {overview ? overview.total_users : "—"}
              </p>
              <p className="mt-1 text-[11px] text-zinc-500">Registered profiles in DB</p>
            </SurfaceCard>

            <SurfaceCard className="p-5">
              <div className="flex items-center justify-between text-xs font-medium text-zinc-400">
                <span>Total Generations</span>
                <Activity className="h-4 w-4 text-indigo-400" />
              </div>
              <p className="mt-3 font-mono text-2xl font-semibold text-zinc-100">
                {overview ? overview.total_generations : "—"}
              </p>
              <p className="mt-1 text-[11px] text-zinc-500">
                {overview
                  ? `${overview.completed_jobs} completed · ${overview.failed_jobs} failed · ${overview.active_jobs} active`
                  : "All-time jobs"}
              </p>
            </SurfaceCard>

            <SurfaceCard className="p-5">
              <div className="flex items-center justify-between text-xs font-medium text-zinc-400">
                <span>Storage Usage (Bucket)</span>
                <HardDrive className="h-4 w-4 text-indigo-400" />
              </div>
              <p className="mt-3 font-mono text-2xl font-semibold text-zinc-100">
                {overview ? formatBytes(overview.total_storage_used_bytes) : "—"}
              </p>
              <p className="mt-1 text-[11px] text-zinc-500">
                {overview
                  ? `${overview.total_images} images · ${overview.total_videos} videos (Cap: ${formatBytes(overview.per_user_storage_cap_bytes)}/user)`
                  : "Private Supabase Storage"}
              </p>
            </SurfaceCard>

            <SurfaceCard className="p-5">
              <div className="flex items-center justify-between text-xs font-medium text-zinc-400">
                <span>Completed Jobs</span>
                <Check className="h-4 w-4 text-emerald-400" />
              </div>
              <p className="mt-3 font-mono text-2xl font-semibold text-emerald-300">
                {overview ? overview.completed_jobs : "—"}
              </p>
              <p className="mt-1 text-[11px] text-zinc-500">Successfully saved outputs</p>
            </SurfaceCard>

            <SurfaceCard className="p-5">
              <div className="flex items-center justify-between text-xs font-medium text-zinc-400">
                <span>Failed / Cancelled Jobs</span>
                <AlertCircle className="h-4 w-4 text-rose-400" />
              </div>
              <p className="mt-3 font-mono text-2xl font-semibold text-rose-300">
                {overview ? `${overview.failed_jobs} / ${overview.cancelled_jobs}` : "—"}
              </p>
              <p className="mt-1 text-[11px] text-zinc-500">Protected by exact credit refunds</p>
            </SurfaceCard>

            <SurfaceCard className="p-5">
              <div className="flex items-center justify-between text-xs font-medium text-zinc-400">
                <span>Active Jobs &amp; Today Quotas</span>
                <Server className="h-4 w-4 text-indigo-400" />
              </div>
              <p className="mt-3 font-mono text-2xl font-semibold text-zinc-100">
                {overview ? overview.active_jobs : "—"}
              </p>
              <p className="mt-1 text-[11px] text-zinc-500">
                {overview
                  ? `Img: ${overview.daily_image_used}/${overview.daily_image_limit} · Vid: ${overview.daily_video_used}/${overview.daily_video_limit} · CF: ${overview.daily_cf_neurons_used ?? 0}/${overview.daily_cf_neuron_limit ?? 9500} neurons · GPU: ${overview.daily_hf_gpu_seconds_used ?? 0}/${overview.daily_hf_gpu_seconds_limit ?? 300}s`
                  : "App-wide daily quotas"}
              </p>
            </SurfaceCard>
          </div>

          <SurfaceCard className="p-5">
            <h2 className="mb-4 text-sm font-semibold text-zinc-100">
              AI Providers &amp; Private Storage Health
            </h2>
            <div className="grid gap-4 md:grid-cols-3">
              {(overview?.providers ?? []).map((prov) => (
                <div
                  key={`${prov.kind}-${prov.provider_name}`}
                  className="rounded-xl border border-zinc-800 bg-zinc-950/70 p-4 space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                      {prov.kind}
                    </span>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                        prov.is_configured
                          ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                          : "border-amber-500/30 bg-amber-500/10 text-amber-300"
                      }`}
                    >
                      {prov.status_label}
                    </span>
                  </div>
                  <p className="truncate text-xs font-medium text-zinc-100">
                    {prov.model_or_target}
                  </p>
                  <p className="text-[11px] text-zinc-400">{prov.detail}</p>
                  <div className="border-t border-zinc-800/80 pt-2 text-[11px] text-zinc-500">
                    Completed: <span className="font-mono text-zinc-300">{prov.completed_jobs}</span>{" "}
                    · Failed: <span className="font-mono text-zinc-300">{prov.failed_jobs}</span>
                    {prov.avg_duration_ms !== null && (
                      <span>
                        {" "}
                        · Avg:{" "}
                        <span className="font-mono text-zinc-300">
                          {(prov.avg_duration_ms / 1000).toFixed(1)}s
                        </span>
                      </span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </SurfaceCard>
        </div>
      )}

      {/* TAB 2: USERS & CREDITS */}
      {activeTab === "users" && (
        <SurfaceCard className="p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">Users &amp; Wallets</h2>
              <p className="text-[11px] text-zinc-500">
                Inspect user balances and issue audited credit adjustments logged directly to
                credit_ledger.
              </p>
            </div>
            <div className="relative w-full sm:w-64">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-zinc-500" />
              <input
                type="search"
                value={userSearch}
                onChange={(e) => setUserSearch(e.target.value)}
                placeholder="Search email or name..."
                className="w-full rounded-xl border border-zinc-800 bg-zinc-950 py-2 pl-8 pr-3 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-indigo-500/60 focus:outline-none"
              />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 text-[11px] uppercase tracking-wider text-zinc-500">
                  <th className="py-2.5 pr-3">User</th>
                  <th className="py-2.5 px-3">Roles</th>
                  <th className="py-2.5 px-3">Video / Image</th>
                  <th className="py-2.5 px-3">Storage</th>
                  <th className="py-2.5 px-3">Jobs</th>
                  <th className="py-2.5 px-3">Joined</th>
                  <th className="py-2.5 px-3">Last Login</th>
                  <th className="py-2.5 pl-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {users.map((u) => (
                  <tr key={u.id} className="hover:bg-zinc-900/40">
                    <td className="py-3 pr-3">
                      <div className="flex items-center gap-2.5">
                        <UserAvatar
                          size="sm"
                          src={u.avatar_url}
                          name={u.full_name}
                          email={u.email}
                        />
                        <div className="min-w-0">
                          <p className="truncate font-medium text-zinc-100">
                            {u.full_name || u.email}
                          </p>
                          <p className="truncate text-[11px] text-zinc-400">{u.email}</p>
                        </div>
                      </div>
                    </td>
                    <td className="py-3 px-3">
                      <div className="flex flex-wrap gap-1">
                        {u.roles.map((r) => (
                          <span
                            key={r}
                            className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                              r === "admin"
                                ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-300"
                                : "border-zinc-700 bg-zinc-900 text-zinc-400"
                            }`}
                          >
                            {r}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="py-3 px-3 font-mono text-zinc-200">
                      {u.video_balance} / {u.image_balance}
                    </td>
                    <td className="py-3 px-3 text-zinc-400">{formatBytes(u.storage_used_bytes)}</td>
                    <td className="py-3 px-3 font-mono text-zinc-300">{u.total_jobs}</td>
                    <td className="py-3 px-3 text-[11px] text-zinc-500">
                      {formatTimestamp(u.created_at)}
                    </td>
                    <td className="py-3 px-3 text-[11px] text-zinc-500">
                      {formatTimestamp(u.last_login_at)}
                    </td>
                    <td className="py-3 pl-3 text-right">
                      <button
                        type="button"
                        onClick={() => {
                          setAdjustTarget(u);
                          setAdjustWalletType("video");
                          setAdjustDelta("10");
                          setAdjustReason("");
                          setErrorMsg(null);
                        }}
                        className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/30 bg-indigo-500/10 px-2.5 py-1.5 text-[11px] font-medium text-indigo-300 hover:bg-indigo-500/20"
                      >
                        <Coins className="h-3 w-3" />
                        <span>Adjust Credits</span>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </SurfaceCard>
      )}

      {/* TAB 3: JOBS MONITOR */}
      {activeTab === "jobs" && (
        <SurfaceCard className="p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">Generation Jobs</h2>
              <p className="text-[11px] text-zinc-500">
                Real database job queue across all users. Unrefunded failed/stuck jobs can be
                safely refunded once.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={jobStatusFilter}
                onChange={(e) => setJobStatusFilter(e.target.value)}
                aria-label="Filter jobs by status"
                className="rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-200 focus:outline-none"
              >
                <option value="all">All statuses</option>
                <option value="active">Active</option>
                <option value="completed">Completed</option>
                <option value="failed">Failed</option>
                <option value="cancelled">Cancelled</option>
              </select>
              <select
                value={jobTypeFilter}
                onChange={(e) => setJobTypeFilter(e.target.value)}
                aria-label="Filter jobs by media type"
                className="rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-200 focus:outline-none"
              >
                <option value="all">All types</option>
                <option value="image">Image</option>
                <option value="video">Video</option>
              </select>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[780px] text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 text-[11px] uppercase tracking-wider text-zinc-500">
                  <th className="py-2.5 pr-3">User &amp; Prompt</th>
                  <th className="py-2.5 px-3">Type</th>
                  <th className="py-2.5 px-3">Status</th>
                  <th className="py-2.5 px-3">Credits</th>
                  <th className="py-2.5 px-3">Duration</th>
                  <th className="py-2.5 px-3">Created</th>
                  <th className="py-2.5 pl-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {jobs.map((job) => {
                  const canRefund = job.status !== "completed" && !job.refunded && job.credit_cost > 0;
                  return (
                    <tr key={job.id} className="hover:bg-zinc-900/40">
                      <td className="max-w-xs py-3 pr-3">
                        <p className="truncate font-medium text-zinc-200">{job.user_email}</p>
                        <p className="line-clamp-1 text-[11px] text-zinc-400">
                          {job.original_prompt}
                        </p>
                        {job.error_message && (
                          <p className="line-clamp-1 text-[10px] text-rose-400">
                            {job.error_message}
                          </p>
                        )}
                      </td>
                      <td className="py-3 px-3 text-[11px] text-zinc-300">{job.job_type}</td>
                      <td className="py-3 px-3">
                        <span
                          className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                            job.status === "completed"
                              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                              : job.status === "failed" || job.status === "cancelled"
                                ? "border-rose-500/30 bg-rose-500/10 text-rose-300"
                                : "border-amber-500/30 bg-amber-500/10 text-amber-300"
                          }`}
                        >
                          {job.status}
                        </span>
                      </td>
                      <td className="py-3 px-3 font-mono text-zinc-200">
                        {job.credit_cost}
                        {job.refunded && (
                          <span className="ml-1 text-[10px] text-emerald-400">(refunded)</span>
                        )}
                      </td>
                      <td className="py-3 px-3 font-mono text-[11px] text-zinc-400">
                        {job.duration_ms !== null ? `${(job.duration_ms / 1000).toFixed(1)}s` : "—"}
                      </td>
                      <td className="py-3 px-3 text-[11px] text-zinc-500">
                        {formatTimestamp(job.created_at)}
                      </td>
                      <td className="py-3 pl-3 text-right">
                        {canRefund ? (
                          <button
                            type="button"
                            disabled={busyAction}
                            onClick={() => void handleManualRefundJob(job)}
                            className="inline-flex items-center gap-1 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-[11px] font-medium text-amber-300 hover:bg-amber-500/20 disabled:opacity-50"
                          >
                            <RotateCcw className="h-3 w-3" />
                            <span>Refund</span>
                          </button>
                        ) : (
                          <span className="text-[11px] text-zinc-600">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </SurfaceCard>
      )}

      {/* TAB 4: PRICING & SYSTEM LIMITS */}
      {activeTab === "settings" && (
        <div className="grid gap-6 lg:grid-cols-12">
          <SurfaceCard className="p-5 space-y-4 lg:col-span-7">
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">Pricing Rules</h2>
              <p className="text-[11px] text-zinc-500">
                Changes take effect immediately in backend quotes and wallet deductions.
              </p>
            </div>
            <div className="space-y-2.5">
              {(settingsData?.pricing ?? []).map((item) => {
                const draft = pricingDrafts[item.setting_key] ?? {
                  credit_cost: String(item.credit_cost),
                  is_active: item.is_active,
                };
                return (
                  <div
                    key={item.setting_key}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3"
                  >
                    <div className="min-w-0">
                      <p className="font-mono text-xs font-medium text-zinc-100">
                        {item.setting_key}
                      </p>
                      <p className="text-[11px] uppercase text-zinc-500">{item.media_type}</p>
                    </div>
                    <div className="flex items-center gap-2.5">
                      <label className="inline-flex items-center gap-1.5 text-[11px] text-zinc-300">
                        <input
                          type="checkbox"
                          checked={draft.is_active}
                          onChange={(e) =>
                            setPricingDrafts((prev) => ({
                              ...prev,
                              [item.setting_key]: { ...draft, is_active: e.target.checked },
                            }))
                          }
                          className="rounded border-zinc-700 bg-zinc-900 text-indigo-500"
                        />
                        <span>Active</span>
                      </label>
                      <input
                        type="number"
                        min={0}
                        max={500}
                        value={draft.credit_cost}
                        onChange={(e) =>
                          setPricingDrafts((prev) => ({
                            ...prev,
                            [item.setting_key]: { ...draft, credit_cost: e.target.value },
                          }))
                        }
                        aria-label={`Credit cost for ${item.setting_key}`}
                        className="w-20 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 font-mono text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                      />
                      <button
                        type="button"
                        disabled={busyAction}
                        onClick={() => void handleSavePricingRow(item.setting_key)}
                        className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-100 hover:bg-zinc-700 disabled:opacity-50"
                      >
                        <Save className="h-3.5 w-3.5" />
                        <span>Save</span>
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </SurfaceCard>

          <SurfaceCard className="h-fit p-5 space-y-4 lg:col-span-5">
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">
                App-Wide Daily Limits &amp; Storage Cap
              </h2>
              <p className="text-[11px] text-zinc-500">
                Stored in <code className="font-mono">system_settings</code> to guard Cloudflare,
                ZeroGPU, and Supabase free tiers.
              </p>
            </div>
            <form onSubmit={handleSaveSystemLimits} className="space-y-3.5">
              <div>
                <label
                  htmlFor="limit-daily-image"
                  className="mb-1 block text-xs font-medium text-zinc-300"
                >
                  Daily Image Generation Limit (App-Wide)
                </label>
                <input
                  id="limit-daily-image"
                  type="number"
                  min={0}
                  max={10000}
                  value={dailyImageLimitInput}
                  onChange={(e) => setDailyImageLimitInput(e.target.value)}
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3.5 py-2 font-mono text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="limit-daily-video"
                  className="mb-1 block text-xs font-medium text-zinc-300"
                >
                  Daily Video Generation Limit (App-Wide)
                </label>
                <input
                  id="limit-daily-video"
                  type="number"
                  min={0}
                  max={1000}
                  value={dailyVideoLimitInput}
                  onChange={(e) => setDailyVideoLimitInput(e.target.value)}
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3.5 py-2 font-mono text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="limit-cf-neurons"
                  className="mb-1 block text-xs font-medium text-zinc-300"
                >
                  Daily Cloudflare Neuron Limit (incl. Safety &amp; Translation)
                </label>
                <input
                  id="limit-cf-neurons"
                  type="number"
                  min={0}
                  max={10000}
                  value={dailyCfNeuronLimitInput}
                  onChange={(e) => setDailyCfNeuronLimitInput(e.target.value)}
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3.5 py-2 font-mono text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                />
                <p className="mt-1 text-[11px] text-zinc-500">
                  Today used: {settingsData?.limits.daily_cf_neurons_used ?? 0} /{" "}
                  {settingsData?.limits.daily_cf_neuron_limit ?? 9500} neurons (10,000 free/day)
                </p>
              </div>

              <div>
                <label
                  htmlFor="limit-hf-gpu-seconds"
                  className="mb-1 block text-xs font-medium text-zinc-300"
                >
                  Daily ZeroGPU Seconds Limit (App-Wide)
                </label>
                <input
                  id="limit-hf-gpu-seconds"
                  type="number"
                  min={0}
                  max={3600}
                  value={dailyHfGpuSecondsLimitInput}
                  onChange={(e) => setDailyHfGpuSecondsLimitInput(e.target.value)}
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3.5 py-2 font-mono text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                />
                <p className="mt-1 text-[11px] text-zinc-500">
                  Today used: {settingsData?.limits.daily_hf_gpu_seconds_used ?? 0}s /{" "}
                  {settingsData?.limits.daily_hf_gpu_seconds_limit ?? 300}s (5 min ZeroGPU free/day)
                </p>
              </div>

              <div>
                <label
                  htmlFor="limit-storage-mb"
                  className="mb-1 block text-xs font-medium text-zinc-300"
                >
                  Per-User Private Storage Cap (MB)
                </label>
                <input
                  id="limit-storage-mb"
                  type="number"
                  min={1}
                  max={1024}
                  value={storageCapMbInput}
                  onChange={(e) => setStorageCapMbInput(e.target.value)}
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3.5 py-2 font-mono text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                />
              </div>

              <button
                type="submit"
                disabled={busyAction}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-500 px-4 py-2.5 text-xs font-semibold text-white hover:bg-indigo-400 disabled:opacity-50"
              >
                <Save className="h-3.5 w-3.5" />
                <span>{busyAction ? "Saving..." : "Save System Limits"}</span>
              </button>
            </form>
          </SurfaceCard>
        </div>
      )}

      {/* Credit Adjustment Modal */}
      {adjustTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-xs">
          <form
            onSubmit={handleAdjustCreditsSubmit}
            className="w-full max-w-md space-y-4 rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Coins className="h-4 w-4 text-indigo-400" />
                <h3 className="text-sm font-semibold text-zinc-100">Adjust User Credits</h3>
              </div>
              <button
                type="button"
                onClick={() => setAdjustTarget(null)}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-3 text-xs">
              <p className="font-medium text-zinc-100">{adjustTarget.email}</p>
              <p className="mt-1 font-mono text-[11px] text-zinc-400">
                Current Video: {adjustTarget.video_balance} · Image: {adjustTarget.image_balance}
              </p>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="adjust-wallet"
                  className="mb-1 block text-xs font-medium text-zinc-300"
                >
                  Wallet Type
                </label>
                <select
                  id="adjust-wallet"
                  value={adjustWalletType}
                  onChange={(e) => setAdjustWalletType(e.target.value as "video" | "image")}
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 focus:outline-none"
                >
                  <option value="video">Video Wallet</option>
                  <option value="image">Image Wallet</option>
                </select>
              </div>
              <div>
                <label
                  htmlFor="adjust-delta"
                  className="mb-1 block text-xs font-medium text-zinc-300"
                >
                  Amount Delta (+ or -)
                </label>
                <input
                  id="adjust-delta"
                  type="number"
                  required
                  min={-1000}
                  max={1000}
                  value={adjustDelta}
                  onChange={(e) => setAdjustDelta(e.target.value)}
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 font-mono text-xs text-zinc-100 focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="adjust-reason"
                className="mb-1 block text-xs font-medium text-zinc-300"
              >
                Audit Reason (saved in credit_ledger)
              </label>
              <input
                id="adjust-reason"
                type="text"
                required
                minLength={3}
                maxLength={250}
                value={adjustReason}
                onChange={(e) => setAdjustReason(e.target.value)}
                placeholder="e.g., Support bonus for testing or manual refund"
                className="w-full rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:outline-none"
              />
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setAdjustTarget(null)}
                className="rounded-xl border border-zinc-800 px-3.5 py-2 text-xs text-zinc-300 hover:bg-zinc-900"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={busyAction}
                className="rounded-xl bg-indigo-500 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-400 disabled:opacity-50"
              >
                {busyAction ? "Applying..." : "Apply Adjustment"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
