import { useState } from "react";
import {
  Activity,
  Download,
  Film,
  FolderKanban,
  SlidersHorizontal,
  Sparkles,
  Upload,
  Video,
} from "lucide-react";
import {
  ComingSoonBadge,
  DisabledActionButton,
  EmptyStateCard,
  PageHeader,
  SurfaceCard,
} from "../components/ui";

type VideoMode = "t2v" | "i2v";

const REAL_STATUS_STEPS = [
  "Preparing prompt",
  "Waiting in queue",
  "Generating",
  "Saving",
  "Completed",
  "Failed",
];

export function VideoStudioPage() {
  const [mode, setMode] = useState<VideoMode>("t2v");

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Studio"
        title="Video Studio"
        description="Generate AI videos from multilingual text or reference images. Video generation activates in Phase 6 (Text-to-Video) and Phase 7 (Image-to-Video)."
        actions={<ComingSoonBadge label="Phases 6–7 · Coming soon" />}
      />

      {/* Mode Switcher */}
      <div className="inline-flex rounded-xl border border-zinc-800 bg-zinc-900/80 p-1">
        <button
          type="button"
          onClick={() => setMode("t2v")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-medium transition sm:text-sm ${
            mode === "t2v"
              ? "bg-zinc-800 text-zinc-50 shadow-xs"
              : "text-zinc-400 hover:text-zinc-100"
          }`}
        >
          <Video className="h-4 w-4" />
          <span>Text-to-Video</span>
          <span className="text-[10px] text-zinc-400">(Phase 6)</span>
        </button>
        <button
          type="button"
          onClick={() => setMode("i2v")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-medium transition sm:text-sm ${
            mode === "i2v"
              ? "bg-zinc-800 text-zinc-50 shadow-xs"
              : "text-zinc-400 hover:text-zinc-100"
          }`}
        >
          <Upload className="h-4 w-4" />
          <span>Image-to-Video</span>
          <span className="text-[10px] text-zinc-400">(Phase 7)</span>
        </button>
      </div>

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Controls Column */}
        <SurfaceCard className="space-y-5 p-6 lg:col-span-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-zinc-100">
              {mode === "t2v" ? "Text-to-Video Controls" : "Image-to-Video Controls"}
            </h2>
            <ComingSoonBadge label="Coming soon" />
          </div>

          {mode === "i2v" && (
            <div>
              <label className="mb-1.5 block text-xs font-medium text-zinc-300">
                Image Upload (Reference Frame)
              </label>
              <div className="flex cursor-not-allowed flex-col items-center justify-center rounded-xl border border-dashed border-zinc-800 bg-zinc-950/60 px-4 py-6 text-center opacity-75">
                <Upload className="h-5 w-5 text-zinc-500" />
                <p className="mt-2 text-xs text-zinc-400">
                  Signed image upload activates in Phase 7 (max 10 MB)
                </p>
                <div className="mt-2">
                  <ComingSoonBadge label="Coming soon" />
                </div>
              </div>
            </div>
          )}

          <div>
            <label htmlFor="video-prompt" className="mb-1.5 block text-xs font-medium text-zinc-300">
              Prompt Input
            </label>
            <textarea
              id="video-prompt"
              disabled
              rows={4}
              placeholder="Multilingual prompt support activates in Phases 4–6 (e.g. English, Hindi, Hinglish)..."
              className="w-full cursor-not-allowed rounded-xl border border-zinc-800 bg-zinc-950/70 px-3.5 py-2.5 text-sm text-zinc-400 placeholder:text-zinc-600 focus:outline-none"
            />
          </div>

          <div>
            <label
              htmlFor="video-negative-prompt"
              className="mb-1.5 block text-xs font-medium text-zinc-300"
            >
              Negative Prompt
            </label>
            <input
              id="video-negative-prompt"
              type="text"
              disabled
              placeholder="Optional artifacts to avoid (Coming soon)"
              className="w-full cursor-not-allowed rounded-xl border border-zinc-800 bg-zinc-950/70 px-3.5 py-2 text-sm text-zinc-400 placeholder:text-zinc-600 focus:outline-none"
            />
          </div>

          {/* Duration, Quality, Aspect Ratio */}
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-zinc-300">Duration</label>
              <select
                disabled
                aria-label="Duration"
                className="w-full cursor-not-allowed rounded-xl border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-xs text-zinc-400"
              >
                <option>Coming soon</option>
              </select>
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-zinc-300">Quality</label>
              <select
                disabled
                aria-label="Quality"
                className="w-full cursor-not-allowed rounded-xl border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-xs text-zinc-400"
              >
                <option>Coming soon</option>
              </select>
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-zinc-300">Aspect Ratio</label>
              <select
                disabled
                aria-label="Aspect Ratio"
                className="w-full cursor-not-allowed rounded-xl border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-xs text-zinc-400"
              >
                <option>Coming soon</option>
              </select>
            </div>
          </div>

          <p className="flex items-start gap-2 rounded-xl border border-zinc-800/80 bg-zinc-950/50 p-3 text-[11px] text-zinc-400">
            <SlidersHorizontal className="mt-0.5 h-3.5 w-3.5 shrink-0 text-indigo-400" />
            <span>
              Only durations, resolutions, and aspect ratios verified against the live Wan ZeroGPU
              Space API will be unlocked in Phase 6.
            </span>
          </p>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-zinc-300">
              Project Selection
            </label>
            <div className="flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950/70 px-3.5 py-2.5 text-xs text-zinc-400">
              <span className="inline-flex items-center gap-2">
                <FolderKanban className="h-3.5 w-3.5 text-zinc-500" />
                My First Project (default after sign-in)
              </span>
              <span className="text-zinc-500">Coming soon</span>
            </div>
          </div>

          {/* Credit Cost Preview */}
          <div className="flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950/80 px-4 py-3">
            <div>
              <p className="text-xs font-medium text-zinc-300">Credit Cost Preview</p>
              <p className="text-[11px] text-zinc-500">Calculated strictly on backend</p>
            </div>
            <span className="font-mono text-sm font-semibold text-zinc-200">— credits</span>
          </div>

          <DisabledActionButton
            label={mode === "t2v" ? "Generate Video" : "Animate Image"}
            icon={Sparkles}
            variant="primary"
            fullWidth
          />
        </SurfaceCard>

        {/* Status + Preview Column */}
        <div className="space-y-6 lg:col-span-7">
          <SurfaceCard className="p-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
                <Activity className="h-4 w-4 text-indigo-400" />
                <span>Real Progress Status</span>
              </div>
              <span className="rounded-full border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-400">
                Status: Idle (no active job)
              </span>
            </div>
            <p className="mt-2 text-xs text-zinc-400">
              Persistent job queue statuses update directly from the database — never fake
              percentages.
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              {REAL_STATUS_STEPS.map((step) => (
                <span
                  key={step}
                  className="rounded-lg border border-zinc-800 bg-zinc-950/70 px-3 py-1.5 text-xs text-zinc-500"
                >
                  {step}
                </span>
              ))}
            </div>
          </SurfaceCard>

          <SurfaceCard className="p-6">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-sm font-semibold text-zinc-100">Video Preview</h2>
              <DisabledActionButton label="Download MP4" icon={Download} />
            </div>

            <EmptyStateCard
              icon={Film}
              badge="Phase 6 · Coming soon"
              title="No video generated yet"
              description="Real MP4 output from the Hugging Face ZeroGPU Space will appear here once saved to private Supabase Storage."
            />
          </SurfaceCard>
        </div>
      </div>
    </div>
  );
}
