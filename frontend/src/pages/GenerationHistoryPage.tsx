import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Download,
  History,
  RefreshCw,
} from "lucide-react";
import { EmptyStateCard, PageHeader, SurfaceCard } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import {
  fetchGenerationsHistory,
  fetchMediaDownloadUrl,
  type GenerationJobOut,
} from "../lib/api";
import { formatTimestamp } from "../lib/format";

const HISTORY_FILTERS = [
  "All",
  "Videos",
  "Images",
  "Completed",
  "Processing",
  "Failed",
] as const;

type HistoryFilter = (typeof HISTORY_FILTERS)[number];

function mapFilterToQuery(filter: HistoryFilter): { media_type: string; status: string } {
  switch (filter) {
    case "Videos":
      return { media_type: "video", status: "all" };
    case "Images":
      return { media_type: "image", status: "all" };
    case "Completed":
      return { media_type: "all", status: "completed" };
    case "Processing":
      return { media_type: "all", status: "processing" };
    case "Failed":
      return { media_type: "all", status: "failed" };
    default:
      return { media_type: "all", status: "all" };
  }
}

export function GenerationHistoryPage() {
  const { session } = useAuth();
  const accessToken = session?.access_token;

  const [activeFilter, setActiveFilter] = useState<HistoryFilter>("All");
  const [jobs, setJobs] = useState<GenerationJobOut[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  const loadHistory = useCallback(async () => {
    if (!accessToken) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const { media_type, status } = mapFilterToQuery(activeFilter);
      const res = await fetchGenerationsHistory(accessToken, {
        media_type,
        status,
        limit: 40,
      });
      setJobs(res.items);
      setTotal(res.total);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load generation history.");
    } finally {
      setLoading(false);
    }
  }, [accessToken, activeFilter]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const handleDownload = async (job: GenerationJobOut) => {
    if (!accessToken || !job.media) return;
    setDownloadingId(job.id);
    try {
      const dl = await fetchMediaDownloadUrl(accessToken, job.media.id);
      const anchor = document.createElement("a");
      anchor.href = dl.download_url;
      anchor.download = dl.filename;
      anchor.rel = "noopener noreferrer";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to sign download link.");
    } finally {
      setDownloadingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Activity"
        title="Generation History"
        description="Inspect persisted generation jobs, detected languages, normalized prompts, timings, and credit refund records."
        actions={
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadHistory()}
            className="inline-flex items-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-3.5 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
        }
      />

      {/* Filter Pills */}
      <div className="flex flex-wrap items-center justify-between gap-3">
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
        <span className="font-mono text-xs text-zinc-500">{total} total jobs</span>
      </div>

      {errorMsg && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Jobs Table */}
      <SurfaceCard className="overflow-hidden">
        <div className="hidden grid-cols-12 border-b border-zinc-800/80 bg-zinc-950/60 px-6 py-3 text-[11px] font-medium uppercase tracking-wider text-zinc-500 md:grid">
          <div className="col-span-2">Job / Lang</div>
          <div className="col-span-1">Type</div>
          <div className="col-span-4">Prompt</div>
          <div className="col-span-2">Status &amp; Credits</div>
          <div className="col-span-2">Created &amp; Timing</div>
          <div className="col-span-1 text-right">Action</div>
        </div>

        {jobs.length > 0 ? (
          <div className="divide-y divide-zinc-800/80">
            {jobs.map((job) => (
              <div
                key={job.id}
                className="grid gap-3 px-6 py-4 text-xs md:grid-cols-12 md:items-center"
              >
                <div className="md:col-span-2">
                  <p className="font-mono text-[11px] text-zinc-300" title={job.id}>
                    {job.id.slice(0, 8)}…
                  </p>
                  <p className="mt-0.5 text-[11px] text-zinc-500">
                    {job.detected_language ? `Lang: ${job.detected_language}` : "—"}
                  </p>
                </div>

                <div className="md:col-span-1">
                  <span className="rounded-md border border-zinc-800 bg-zinc-950 px-2 py-0.5 text-[10px] font-medium uppercase text-zinc-300">
                    {job.job_type.includes("image") ? "Image" : "Video"}
                  </span>
                </div>

                <div className="space-y-1 md:col-span-4">
                  <p className="line-clamp-2 font-medium text-zinc-100">
                    <span className="text-zinc-400">Original: </span>
                    {job.original_prompt}
                  </p>
                  <p className="line-clamp-2 text-[11px] text-indigo-200/90">
                    <span className="text-zinc-400">Sent to model: </span>
                    {job.normalized_prompt || job.original_prompt}
                  </p>
                  {!job.job_type.includes("image") && (
                    <p className="font-mono text-[10px] text-zinc-500">
                      {job.settings_json?.engine === "ltx" ? "LTX-2.3 (Audio)" : "Wan 2.2"}
                      {job.settings_json?.resolution
                        ? ` · ${
                            job.settings_json.resolution === "1024p_upscaled"
                              ? "1024p (Upscaled)"
                              : String(job.settings_json.resolution)
                          }`
                        : ""}
                      {job.settings_json?.aspect_ratio
                        ? ` · ${String(job.settings_json.aspect_ratio)}`
                        : ""}
                      {job.settings_json?.engine !== "ltx" && job.settings_json?.steps != null
                        ? ` · ${String(job.settings_json.steps)} steps · CFG ${String(job.settings_json.guidance_scale ?? 1.0)} / ${String(job.settings_json.guidance_scale_2 ?? 1.0)}`
                        : ""}
                    </p>
                  )}
                  {job.error_message && (
                    <p className="text-[11px] text-rose-300">{job.error_message}</p>
                  )}
                </div>

                <div className="space-y-1 md:col-span-2">
                  <span
                    className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                      job.status === "completed"
                        ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                        : job.status === "failed"
                          ? "border-rose-500/30 bg-rose-500/10 text-rose-300"
                          : "border-indigo-500/30 bg-indigo-500/10 text-indigo-300"
                    }`}
                  >
                    {job.status === "completed" ? (
                      <CheckCircle2 className="h-3 w-3" />
                    ) : job.status === "failed" ? (
                      <AlertCircle className="h-3 w-3" />
                    ) : (
                      <Clock className="h-3 w-3" />
                    )}
                    {job.status_label}
                  </span>
                  <p className="text-[11px] text-zinc-500">
                    {job.credit_cost} credits{" "}
                    {job.refunded ? (
                      <span className="text-emerald-400">(refunded)</span>
                    ) : null}
                  </p>
                </div>

                <div className="text-[11px] text-zinc-400 md:col-span-2">
                  <p>{formatTimestamp(job.created_at)}</p>
                  <p className="font-mono text-zinc-500">
                    {job.duration_ms != null ? `${(job.duration_ms / 1000).toFixed(2)}s` : "—"}
                  </p>
                </div>

                <div className="flex md:col-span-1 md:justify-end">
                  {job.media ? (
                    <button
                      type="button"
                      disabled={downloadingId === job.id}
                      onClick={() => void handleDownload(job)}
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800 px-2.5 py-1.5 text-[11px] font-medium text-zinc-100 hover:bg-zinc-700 disabled:opacity-50"
                    >
                      <Download className="h-3.5 w-3.5" />
                      <span className="md:hidden">Download</span>
                    </button>
                  ) : (
                    <span className="text-[11px] text-zinc-600">—</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="p-6">
            <EmptyStateCard
              icon={History}
              badge={`Filter: ${activeFilter}`}
              title={`No ${activeFilter === "All" ? "" : activeFilter.toLowerCase() + " "}jobs recorded yet`}
              description="Generation jobs stored in Supabase PostgreSQL appear here with real timestamps, provider durations, and refund/download controls."
            />
          </div>
        )}
      </SurfaceCard>
    </div>
  );
}
