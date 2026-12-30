import { useEffect, useState } from "react";
import { CheckCircle2, Clock, Film, Image, RefreshCw } from "lucide-react";
import type { GenerationJobOut } from "../lib/api";

const PIPELINE_STEPS = [
  { key: "preparing_prompt", label: "Preparing prompt" },
  { key: "waiting_in_queue", label: "Waiting in queue" },
  { key: "generating", label: "Generating" },
  { key: "saving", label: "Saving" },
] as const;

const STATUS_DESCRIPTIONS: Record<string, string> = {
  preparing_prompt: "Detecting language, running safety checks, and normalizing prompt...",
  waiting_in_queue: "Your spot is reserved in the queue. Waiting for the active worker slot...",
  generating: "Rendering directly on free cloud GPU. Target under 2 minutes (queues can vary)...",
  saving: "Encrypting and saving your file into private Supabase cloud storage...",
};

function formatElapsedSeconds(anchorIso: string | null | undefined, nowMs: number): string {
  if (!anchorIso) return "00:00";
  const startedMs = Date.parse(anchorIso);
  if (Number.isNaN(startedMs)) return "00:00";
  const totalSec = Math.max(0, Math.floor((nowMs - startedMs) / 1000));
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function GenerationProgressPanel({
  job,
  kind,
}: {
  job: GenerationJobOut;
  kind: "video" | "image";
}) {
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const currentIndex = PIPELINE_STEPS.findIndex((s) => s.key === job.status);
  const elapsed = formatElapsedSeconds(job.started_at || job.created_at, nowMs);
  const detailText =
    STATUS_DESCRIPTIONS[job.status] || "Processing your request on the backend worker...";
  const Icon = kind === "video" ? Film : Image;

  return (
    <div className="relative overflow-hidden rounded-2xl border border-indigo-500/30 bg-gradient-to-b from-zinc-950 via-zinc-950 to-indigo-950/20 p-6 sm:p-8">
      {/* Centered orbital animation + real elapsed timer */}
      <div className="flex flex-col items-center text-center">
        <div className="relative flex h-20 w-20 items-center justify-center">
          <span className="absolute inset-0 rounded-full border-2 border-indigo-500/20" />
          <span className="absolute inset-0 animate-spin rounded-full border-2 border-transparent border-t-indigo-400 border-r-violet-400" />
          <span className="absolute inset-2.5 animate-pulse rounded-full bg-indigo-500/10" />
          <Icon className="relative h-7 w-7 text-indigo-300" />
        </div>

        <div className="mt-4 inline-flex items-center gap-2 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-3 py-1 text-xs font-medium text-indigo-200">
          <RefreshCw className="h-3 w-3 animate-spin" />
          <span>{job.status_label}</span>
          <span className="text-indigo-400">·</span>
          <span className="inline-flex items-center gap-1 font-mono text-[11px] text-zinc-200">
            <Clock className="h-3 w-3 text-indigo-300" />
            {elapsed} elapsed
          </span>
        </div>

        <h3 className="mt-3 text-sm font-semibold text-zinc-100">
          {kind === "video" ? "Creating your AI video..." : "Creating your AI image..."}
        </h3>
        <p className="mt-1.5 max-w-md text-xs leading-relaxed text-zinc-400">{detailText}</p>

        {/* Honest indeterminate shimmer bar (never fake percentages) */}
        <div
          className="mt-5 h-1.5 w-full max-w-md overflow-hidden rounded-full bg-zinc-800/90"
          role="progressbar"
          aria-valuetext={job.status_label}
          aria-label="Generation in progress"
        >
          <div className="animate-novavideo-bar h-full w-1/3 rounded-full bg-gradient-to-r from-indigo-500 via-violet-400 to-indigo-500" />
        </div>
      </div>

      {/* Live 4-step pipeline checklist */}
      <div className="mx-auto mt-6 grid max-w-lg grid-cols-2 gap-2.5 sm:grid-cols-4">
        {PIPELINE_STEPS.map((step, idx) => {
          const isCompleted = currentIndex > idx;
          const isCurrent = currentIndex === idx;
          return (
            <div
              key={step.key}
              className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-[11px] transition ${
                isCurrent
                  ? "border-indigo-500/50 bg-indigo-500/15 font-medium text-indigo-100"
                  : isCompleted
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
                    : "border-zinc-800/80 bg-zinc-900/60 text-zinc-500"
              }`}
            >
              {isCompleted ? (
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
              ) : isCurrent ? (
                <RefreshCw className="h-3.5 w-3.5 shrink-0 animate-spin text-indigo-400" />
              ) : (
                <span className="h-2 w-2 shrink-0 rounded-full bg-zinc-700" />
              )}
              <span className="truncate">{step.label}</span>
            </div>
          );
        })}
      </div>

      <p className="mt-5 text-center text-[11px] text-zinc-500">
        Your job is safely stored in PostgreSQL — refreshing or switching pages will not lose progress.
      </p>
    </div>
  );
}
