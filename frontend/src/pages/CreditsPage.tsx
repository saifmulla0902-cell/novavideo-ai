import { useEffect, useState } from "react";
import { Clock, Coins, ReceiptText, RefreshCw, ShieldCheck } from "lucide-react";
import { ComingSoonBadge, EmptyStateCard, PageHeader, SurfaceCard } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { formatCountdown, formatTimestamp } from "../lib/format";

export function CreditsPage() {
  const { userState, syncing, refreshUserState } = useAuth();
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const videoWallet = userState?.wallets.video ?? null;
  const imageWallet = userState?.wallets.image ?? null;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Billing & Quotas"
        title="Credits"
        description="Separate video and image credit wallets, 24-hour individual reset schedule, transparent backend pricing, and ledger history."
        actions={
          <button
            type="button"
            disabled={syncing}
            onClick={() => void refreshUserState()}
            className="inline-flex items-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-3.5 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
            <span>Refresh Wallets</span>
          </button>
        }
      />

      {/* Real Wallet Balances from Backend */}
      <div className="grid gap-4 sm:grid-cols-3">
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
              ? `Daily allowance: ${videoWallet.daily_allowance} credits / 24h`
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
              ? `Daily allowance: ${imageWallet.daily_allowance} credits / 24h`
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
            {videoWallet ? `At ${formatTimestamp(videoWallet.next_reset_at)}` : "Starts at signup"}
          </p>
        </SurfaceCard>
      </div>

      {/* Pricing Rules Reference */}
      <div className="grid gap-6 lg:grid-cols-2">
        <SurfaceCard className="p-6">
          <h2 className="text-sm font-semibold text-zinc-100">Video Pricing Schedule</h2>
          <p className="mt-1 text-xs text-zinc-400">
            Calculated exclusively by the backend. Options depend on connected ZeroGPU model support.
          </p>
          <div className="mt-4 overflow-hidden rounded-xl border border-zinc-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-zinc-950 text-zinc-400">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Duration</th>
                  <th className="px-4 py-2.5 font-medium">480p</th>
                  <th className="px-4 py-2.5 font-medium">720p</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/80 bg-zinc-950/50 text-zinc-300">
                <tr>
                  <td className="px-4 py-2.5">4 seconds</td>
                  <td className="px-4 py-2.5 font-mono">10 credits</td>
                  <td className="px-4 py-2.5 font-mono">20 credits</td>
                </tr>
                <tr>
                  <td className="px-4 py-2.5">6 seconds</td>
                  <td className="px-4 py-2.5 font-mono">15 credits</td>
                  <td className="px-4 py-2.5 font-mono">30 credits</td>
                </tr>
                <tr>
                  <td className="px-4 py-2.5">8 seconds</td>
                  <td className="px-4 py-2.5 font-mono">20 credits</td>
                  <td className="px-4 py-2.5 font-mono">40 credits</td>
                </tr>
              </tbody>
            </table>
          </div>
        </SurfaceCard>

        <SurfaceCard className="p-6">
          <h2 className="text-sm font-semibold text-zinc-100">Image Pricing &amp; Refund Policy</h2>
          <p className="mt-1 text-xs text-zinc-400">
            Separate wallet with atomic credit reservation and guaranteed non-duplicated refunds.
          </p>
          <div className="mt-4 space-y-2.5 text-xs">
            <div className="flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950/60 px-4 py-3">
              <span className="text-zinc-300">Standard Text-to-Image</span>
              <span className="font-mono text-zinc-100">5 credits</span>
            </div>
            <div className="flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950/60 px-4 py-3">
              <span className="text-zinc-300">High-Quality Generation</span>
              <span className="font-mono text-zinc-100">10 credits</span>
            </div>
            <div className="flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950/60 px-4 py-3">
              <span className="text-zinc-300">Standard Image Editing</span>
              <span className="font-mono text-zinc-100">5 credits</span>
            </div>
          </div>
          <p className="mt-4 flex items-center gap-2 text-xs text-zinc-400">
            <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-400" />
            <span>Failed or timed-out jobs trigger exact single refunds via idempotency keys.</span>
          </p>
        </SurfaceCard>
      </div>

      {/* Transaction History Endpoint Activates in Phase 4 */}
      <SurfaceCard className="p-6">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-base font-semibold text-zinc-100">Credit Transaction History</h2>
          <ComingSoonBadge label="Phase 4" />
        </div>
        <EmptyStateCard
          icon={ReceiptText}
          badge="Credit Ledger · Phase 4"
          title="Credit history endpoint activates in Phase 4"
          description="Your initial signup grant is recorded in PostgreSQL; full ledger filtering, 24h auto-resets, and quote endpoints arrive in Phase 4."
        />
      </SurfaceCard>
    </div>
  );
}
