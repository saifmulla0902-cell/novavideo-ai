import { useState } from "react";
import { History } from "lucide-react";
import { ComingSoonBadge, EmptyStateCard, PageHeader, SurfaceCard } from "../components/ui";

const HISTORY_FILTERS = [
  "All",
  "Videos",
  "Images",
  "Completed",
  "Processing",
  "Failed",
] as const;

type HistoryFilter = (typeof HISTORY_FILTERS)[number];

export function GenerationHistoryPage() {
  const [activeFilter, setActiveFilter] = useState<HistoryFilter>("All");

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Activity"
        title="Generation History"
        description="Inspect persisted generation jobs, prompt metadata, actual generation timings, statuses, and credit outcomes."
        actions={<ComingSoonBadge label="Phases 5–6 · Coming soon" />}
      />

      {/* Filter Pills */}
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Filter generation history">
        {HISTORY_FILTERS.map((filter) => {
          const isActive = activeFilter === filter;
          return (
            <button
              key={filter}
              type="button"
              role="tab"
              aria-selected={isActive}
              onClick={() => setActiveFilter(filter)}
              className={`rounded-xl border px-3.5 py-2 text-xs font-medium transition ${
                isActive
                  ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-200"
                  : "border-zinc-800 bg-zinc-900/70 text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
              }`}
            >
              {filter}
            </button>
          );
        })}
      </div>

      {/* Table Shell + Empty State */}
      <SurfaceCard className="overflow-hidden">
        <div className="hidden grid-cols-12 border-b border-zinc-800/80 bg-zinc-950/60 px-6 py-3 text-[11px] font-medium uppercase tracking-wider text-zinc-500 md:grid">
          <div className="col-span-2">Job ID</div>
          <div className="col-span-1">Type</div>
          <div className="col-span-4">Prompt</div>
          <div className="col-span-2">Status</div>
          <div className="col-span-2">Created</div>
          <div className="col-span-1 text-right">Actions</div>
        </div>

        <div className="p-6">
          <EmptyStateCard
            icon={History}
            badge={`Filter: ${activeFilter}`}
            title={`No ${activeFilter === "All" ? "" : activeFilter.toLowerCase() + " "}jobs recorded yet`}
            description="Generation jobs stored in Supabase PostgreSQL will appear here with real timestamps, provider durations, and refund/download controls."
          />
        </div>
      </SurfaceCard>
    </div>
  );
}
