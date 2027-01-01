import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Calculator,
  Clock,
  Coins,
  ReceiptText,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { EmptyStateCard, PageHeader, SurfaceCard } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import {
  fetchCreditsBalance,
  fetchCreditsHistory,
  fetchCreditsPricing,
  fetchGenerationQuote,
  type CreditLedgerEntryOut,
  type CreditsBalanceResponse,
  type PricingListResponse,
  type QuoteRequest,
  type QuoteResponse,
} from "../lib/api";
import { formatCountdown, formatTimestamp } from "../lib/format";

const ENTRY_LABELS: Record<string, string> = {
  signup_grant: "Signup Grant",
  daily_reset: "24h Reset",
  reserve: "Reserved",
  refund: "Refund",
  admin_adjustment: "Admin Adjustment",
};

export function CreditsPage() {
  const { session, userState, refreshUserState } = useAuth();
  const [balanceData, setBalanceData] = useState<CreditsBalanceResponse | null>(null);
  const [pricingData, setPricingData] = useState<PricingListResponse | null>(null);
  const [historyItems, setHistoryItems] = useState<CreditLedgerEntryOut[]>([]);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [walletFilter, setWalletFilter] = useState<"all" | "video" | "image">("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  // Quote tester state
  const [quoteMediaType, setQuoteMediaType] = useState<"image" | "video">("video");
  const [quoteEngine, setQuoteEngine] = useState<"wan" | "ltx">("wan");
  const [quoteDuration, setQuoteDuration] = useState<2 | 3 | 4 | 6 | 8>(4);
  const [quoteResolution, setQuoteResolution] = useState<
    "480p" | "512p" | "720p" | "1024p_upscaled"
  >("480p");
  const [quoteQuality, setQuoteQuality] = useState<
    "standard" | "high_quality" | "standard_editing"
  >("standard");
  const [quoteResult, setQuoteResult] = useState<QuoteResponse | null>(null);
  const [quoteLoading, setQuoteLoading] = useState(false);

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const loadCreditsData = useCallback(async () => {
    if (!session?.access_token) return;
    setLoading(true);
    setError(null);
    try {
      const [bal, pricing, hist] = await Promise.all([
        fetchCreditsBalance(session.access_token),
        fetchCreditsPricing(),
        fetchCreditsHistory(session.access_token, {
          wallet_type: walletFilter === "all" ? undefined : walletFilter,
          limit: 50,
          offset: 0,
        }),
      ]);
      setBalanceData(bal);
      setPricingData(pricing);
      setHistoryItems(hist.items);
      setHistoryTotal(hist.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load credit engine data.");
    } finally {
      setLoading(false);
    }
  }, [session?.access_token, walletFilter]);

  useEffect(() => {
    if (session?.access_token && userState) {
      void loadCreditsData();
    }
  }, [loadCreditsData, session?.access_token, userState]);

  const handleRefresh = async () => {
    await refreshUserState();
    await loadCreditsData();
  };

  const handleCheckQuote = async () => {
    if (!session?.access_token) return;
    setQuoteLoading(true);
    setError(null);
    try {
      const payload: QuoteRequest =
        quoteMediaType === "video"
          ? {
              media_type: "video",
              engine: quoteEngine,
              duration_seconds: quoteDuration,
              resolution: quoteResolution,
            }
          : {
              media_type: "image",
              quality: quoteQuality,
            };
      const result = await fetchGenerationQuote(session.access_token, payload);
      setQuoteResult(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to calculate backend quote.");
    } finally {
      setQuoteLoading(false);
    }
  };

  const videoWallet = balanceData?.video ?? userState?.wallets.video ?? null;
  const imageWallet = balanceData?.image ?? userState?.wallets.image ?? null;
  const appDailyUsage = balanceData?.app_daily_usage ?? null;
  const anyQuotaExhausted = Boolean(
    appDailyUsage &&
      (appDailyUsage.image_used >= appDailyUsage.image_limit ||
        appDailyUsage.video_used >= appDailyUsage.video_limit),
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Billing & Quotas"
        title="Credits"
        description="Separate video and image credit wallets, 24-hour individual reset schedule, backend-calculated pricing & quotes, and transaction history."
        actions={
          <button
            type="button"
            disabled={loading}
            onClick={() => void handleRefresh()}
            className="inline-flex items-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-3.5 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            <span>Refresh Wallets</span>
          </button>
        }
      />

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
          <span>{error}</span>
        </div>
      )}

      {anyQuotaExhausted && (
        <div className="flex items-center gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
          <AlertCircle className="h-4 w-4 shrink-0 text-amber-400" />
          <span>Today&apos;s free GPU quota is finished. Please try again later.</span>
        </div>
      )}

      {/* Real Wallet Balances */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400">Video Wallet</span>
            <Coins className="h-4 w-4 text-indigo-400" />
          </div>
          <p className="mt-4 font-mono text-3xl font-semibold text-zinc-100">
            {videoWallet ? videoWallet.balance : "—"}
          </p>
          <p className="mt-1 text-xs text-zinc-500">
            {videoWallet
              ? `Allowance: ${videoWallet.daily_allowance} credits / 24h`
              : "Loading wallet..."}
          </p>
        </SurfaceCard>

        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400">Image Wallet</span>
            <Coins className="h-4 w-4 text-indigo-400" />
          </div>
          <p className="mt-4 font-mono text-3xl font-semibold text-zinc-100">
            {imageWallet ? imageWallet.balance : "—"}
          </p>
          <p className="mt-1 text-xs text-zinc-500">
            {imageWallet
              ? `Allowance: ${imageWallet.daily_allowance} credits / 24h`
              : "Loading wallet..."}
          </p>
        </SurfaceCard>

        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400">Next Individual Reset</span>
            <Clock className="h-4 w-4 text-indigo-400" />
          </div>
          <p className="mt-4 font-mono text-2xl font-semibold text-zinc-100">
            {formatCountdown(videoWallet?.next_reset_at, nowMs)}
          </p>
          <p className="mt-1 text-xs text-zinc-500">
            {videoWallet ? formatTimestamp(videoWallet.next_reset_at) : "Starts at signup"}
          </p>
        </SurfaceCard>

        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400">App Daily Limits</span>
            <ShieldCheck className="h-4 w-4 text-emerald-400" />
          </div>
          <div className="mt-4 space-y-1 font-mono text-sm text-zinc-200">
            <p>
              Images:{" "}
              {appDailyUsage ? `${appDailyUsage.image_used} / ${appDailyUsage.image_limit}` : "—"}
            </p>
            <p>
              Videos:{" "}
              {appDailyUsage ? `${appDailyUsage.video_used} / ${appDailyUsage.video_limit}` : "—"}
            </p>
          </div>
          <p className="mt-1 text-[11px] text-zinc-500">Enforced on backend</p>
        </SurfaceCard>
      </div>

      {/* Authoritative Backend Pricing + Live Quote Checker */}
      <div className="grid gap-6 lg:grid-cols-2">
        <SurfaceCard className="p-6">
          <h2 className="text-sm font-semibold text-zinc-100">
            Backend Credit Pricing ({pricingData ? "Live" : "Loading..."})
          </h2>
          <p className="mt-1 text-xs text-zinc-400">
            Loaded from <code className="font-mono">/api/v1/credits/pricing</code>. Frontend never
            decides prices.
          </p>

          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950/50">
              <div className="border-b border-zinc-800 px-3.5 py-2 text-xs font-medium text-zinc-300">
                Video Options
              </div>
              <ul className="divide-y divide-zinc-800/70 text-xs">
                {(pricingData?.video ?? []).map((item) => {
                  const resRaw = String(item.spec_json.resolution ?? "");
                  const resLabel =
                    resRaw === "1024p_upscaled"
                      ? "1024p (Upscaled)"
                      : resRaw === "512p"
                        ? "480p/512p"
                        : resRaw;
                  const hasAudio = Boolean(item.spec_json.audio);
                  return (
                    <li key={item.setting_key} className="flex justify-between px-3.5 py-2">
                      <span className="text-zinc-400">
                        {String(item.spec_json.duration_seconds)}s · {resLabel}
                        {hasAudio ? " (Audio)" : ""}
                      </span>
                      <span className="font-mono text-zinc-100">{item.credit_cost} cr</span>
                    </li>
                  );
                })}
              </ul>
            </div>

            <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950/50">
              <div className="border-b border-zinc-800 px-3.5 py-2 text-xs font-medium text-zinc-300">
                Image Options
              </div>
              <ul className="divide-y divide-zinc-800/70 text-xs">
                {(pricingData?.image ?? []).map((item) => (
                  <li key={item.setting_key} className="flex justify-between px-3.5 py-2">
                    <span className="capitalize text-zinc-400">
                      {String(item.spec_json.quality).replace(/_/g, " ")}
                    </span>
                    <span className="font-mono text-zinc-100">{item.credit_cost} cr</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </SurfaceCard>

        <SurfaceCard className="p-6">
          <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
            <Calculator className="h-4 w-4 text-indigo-400" />
            <span>Backend Quote Checker</span>
          </div>
          <p className="mt-1 text-xs text-zinc-400">
            Verify exact backend cost, wallet affordability, and app-wide quota via{" "}
            <code className="font-mono">POST /api/v1/generations/quote</code>.
          </p>

          <div className="mt-4 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setQuoteMediaType("video")}
              className={`rounded-lg border px-3 py-1.5 text-xs font-medium ${
                quoteMediaType === "video"
                  ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-200"
                  : "border-zinc-800 bg-zinc-950 text-zinc-400"
              }`}
            >
              Video Quote
            </button>
            <button
              type="button"
              onClick={() => setQuoteMediaType("image")}
              className={`rounded-lg border px-3 py-1.5 text-xs font-medium ${
                quoteMediaType === "image"
                  ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-200"
                  : "border-zinc-800 bg-zinc-950 text-zinc-400"
              }`}
            >
              Image Quote
            </button>
          </div>

          {quoteMediaType === "video" ? (
            <div className="mt-3 grid gap-3 sm:grid-cols-3">
              <select
                value={quoteEngine}
                onChange={(e) => {
                  const nextEngine = e.target.value as "wan" | "ltx";
                  setQuoteEngine(nextEngine);
                  if (nextEngine === "ltx") {
                    setQuoteDuration((prev) => ([2, 3, 4].includes(prev) ? prev : 4));
                    setQuoteResolution("720p");
                  } else {
                    setQuoteDuration((prev) => (prev === 2 ? 3 : prev));
                    setQuoteResolution("480p");
                  }
                }}
                aria-label="Quote video engine"
                className="rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-200"
              >
                <option value="wan">Wan 2.2 (Silent)</option>
                <option value="ltx">LTX-2.3 (Audio)</option>
              </select>
              <select
                value={quoteDuration}
                onChange={(e) => setQuoteDuration(Number(e.target.value) as 2 | 3 | 4 | 6 | 8)}
                aria-label="Quote duration"
                className="rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-200"
              >
                {quoteEngine === "ltx" && <option value={2}>2 seconds (Fast)</option>}
                <option value={3}>3 seconds (Fast)</option>
                <option value={4}>4 seconds</option>
                {quoteEngine === "wan" && <option value={6}>6 seconds</option>}
                {quoteEngine === "wan" && <option value={8}>8 seconds</option>}
              </select>
              <select
                value={quoteResolution}
                onChange={(e) =>
                  setQuoteResolution(
                    e.target.value as "480p" | "512p" | "720p" | "1024p_upscaled",
                  )
                }
                aria-label="Quote resolution"
                className="rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-200"
              >
                {quoteEngine === "ltx" ? (
                  <>
                    <option value="512p">480p / 512p (8–15 cr · Audio)</option>
                    <option value="720p">720p (12–20 cr · Audio)</option>
                    <option value="1024p_upscaled">1024p (Upscaled) (14–20 cr · 1:1/3:2/2:3)</option>
                  </>
                ) : (
                  <option value="480p">480p (Wan Silent)</option>
                )}
              </select>
            </div>
          ) : (
            <div className="mt-3">
              <select
                value={quoteQuality}
                onChange={(e) =>
                  setQuoteQuality(
                    e.target.value as "standard" | "high_quality" | "standard_editing",
                  )
                }
                aria-label="Quote quality"
                className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-200"
              >
                <option value="standard">Standard (5 credits)</option>
                <option value="high_quality">High-Quality (10 credits)</option>
                <option value="standard_editing">Standard Editing (5 credits)</option>
              </select>
            </div>
          )}

          <button
            type="button"
            disabled={quoteLoading}
            onClick={() => void handleCheckQuote()}
            className="mt-4 rounded-xl bg-indigo-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-indigo-400 disabled:opacity-50"
          >
            {quoteLoading ? "Calculating..." : "Calculate Backend Quote"}
          </button>

          {quoteResult && (
            <div className="mt-4 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3.5 text-xs">
              <div className="flex justify-between">
                <span className="text-zinc-400">Cost</span>
                <span className="font-mono font-semibold text-zinc-100">
                  {quoteResult.credit_cost} credits ({quoteResult.wallet_type})
                </span>
              </div>
              <div className="mt-1.5 flex justify-between">
                <span className="text-zinc-400">Current → After</span>
                <span className="font-mono text-zinc-200">
                  {quoteResult.current_balance} → {quoteResult.balance_after}
                </span>
              </div>
              <div className="mt-2">
                {quoteResult.reason ? (
                  <span className="text-rose-300">{quoteResult.reason}</span>
                ) : (
                  <span className="text-emerald-400">
                    Eligible (balance &amp; daily quota available)
                  </span>
                )}
              </div>
            </div>
          )}
        </SurfaceCard>
      </div>

      {/* Real Credit Transaction History */}
      <SurfaceCard className="p-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-zinc-100">
              Credit Transaction History ({historyTotal})
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">
              Auditable ledger entries from <code className="font-mono">credit_ledger</code>.
            </p>
          </div>
          <div className="flex gap-2">
            {(["all", "video", "image"] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setWalletFilter(tab)}
                className={`rounded-lg border px-3 py-1.5 text-xs font-medium capitalize ${
                  walletFilter === tab
                    ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-200"
                    : "border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {tab}
              </button>
            ))}
          </div>
        </div>

        {historyItems.length === 0 ? (
          <EmptyStateCard
            icon={ReceiptText}
            title="No credit transactions yet"
            description="Credit grants, 24h resets, generation reservations, and exact refunds will appear here."
          />
        ) : (
          <div className="overflow-x-auto rounded-xl border border-zinc-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-zinc-950 text-zinc-400">
                <tr>
                  <th className="px-4 py-3 font-medium">Type</th>
                  <th className="px-4 py-3 font-medium">Wallet</th>
                  <th className="px-4 py-3 font-medium">Delta</th>
                  <th className="px-4 py-3 font-medium">Balance After</th>
                  <th className="px-4 py-3 font-medium">Description</th>
                  <th className="px-4 py-3 font-medium">Date</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/80 bg-zinc-950/40 text-zinc-300">
                {historyItems.map((entry) => (
                  <tr key={entry.id}>
                    <td className="px-4 py-3 font-medium text-zinc-100">
                      {ENTRY_LABELS[entry.entry_type] ?? entry.entry_type}
                    </td>
                    <td className="px-4 py-3 capitalize text-zinc-400">{entry.wallet_type}</td>
                    <td
                      className={`px-4 py-3 font-mono font-semibold ${
                        entry.amount_delta >= 0 ? "text-emerald-400" : "text-rose-400"
                      }`}
                    >
                      {entry.amount_delta >= 0 ? `+${entry.amount_delta}` : entry.amount_delta}
                    </td>
                    <td className="px-4 py-3 font-mono text-zinc-200">{entry.balance_after}</td>
                    <td className="px-4 py-3 text-zinc-400">{entry.description}</td>
                    <td className="px-4 py-3 font-mono text-[11px] text-zinc-500">
                      {formatTimestamp(entry.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </SurfaceCard>
    </div>
  );
}
