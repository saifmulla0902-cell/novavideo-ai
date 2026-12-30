import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Coins,
  Download,
  Film,
  FolderKanban,
  Globe,
  RefreshCw,
  SlidersHorizontal,
  Sparkles,
  Upload,
  Video,
  X,
} from "lucide-react";
import {
  ComingSoonBadge,
  DisabledActionButton,
  EmptyStateCard,
  PageHeader,
  SurfaceCard,
} from "../components/ui";
import { GenerationProgressPanel } from "../components/GenerationProgressPanel";
import { useAuth } from "../context/AuthContext";
import {
  analyzePromptText,
  cancelGenerationJob,
  createVideoGeneration,
  fetchGenerationsHistory,
  fetchGenerationQuote,
  fetchGenerationStatus,
  fetchMediaDownloadUrl,
  fetchVideoCapabilities,
  type GenerationJobOut,
  type PromptAnalysisResponse,
  type QuoteResponse,
  type VideoCapabilitiesResponse,
} from "../lib/api";
import { fetchProjects, type ProjectOut } from "../lib/projectsApi";
import { formatBytes } from "../lib/format";

type VideoMode = "t2v" | "i2v";

const IN_FLIGHT_STATUSES = new Set([
  "preparing_prompt",
  "waiting_in_queue",
  "generating",
  "saving",
]);

const REAL_STATUS_STEPS = [
  { key: "preparing_prompt", label: "Preparing prompt" },
  { key: "waiting_in_queue", label: "Waiting in queue" },
  { key: "generating", label: "Generating" },
  { key: "saving", label: "Saving" },
  { key: "completed", label: "Completed" },
  { key: "failed", label: "Failed" },
];

function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `vid-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function VideoStudioPage() {
  const { session, userState, refreshUserState } = useAuth();
  const accessToken = session?.access_token;

  const [mode, setMode] = useState<VideoMode>("t2v");
  const [prompt, setPrompt] = useState("");
  const [negativePrompt, setNegativePrompt] = useState("");
  const [durationSeconds, setDurationSeconds] = useState<number>(4);
  const [resolution, setResolution] = useState<string>("480p");
  const [aspectRatio, setAspectRatio] = useState<string>("16:9");
  const [idempotencyKey, setIdempotencyKey] = useState(() => generateIdempotencyKey());

  const [capabilities, setCapabilities] = useState<VideoCapabilitiesResponse | null>(null);
  const [quote, setQuote] = useState<QuoteResponse | null>(null);
  const [analysis, setAnalysis] = useState<PromptAnalysisResponse | null>(null);
  const [analyzingPrompt, setAnalyzingPrompt] = useState(false);

  const [activeJob, setActiveJob] = useState<GenerationJobOut | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [projects, setProjects] = useState<ProjectOut[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");

  const loadCapabilitiesAndResume = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [caps, latestHistory, projectRes] = await Promise.all([
        fetchVideoCapabilities(accessToken),
        fetchGenerationsHistory(accessToken, { media_type: "video", limit: 1 }),
        fetchProjects(accessToken),
      ]);
      setCapabilities(caps);
      setProjects(projectRes.items);
      setSelectedProjectId((prev) => {
        if (prev && projectRes.items.some((p) => p.id === prev)) return prev;
        return (
          projectRes.items.find((p) => p.is_default)?.id ?? projectRes.items[0]?.id ?? ""
        );
      });
      if (caps.supported_durations.length > 0) {
        setDurationSeconds(caps.supported_durations[0]);
      }
      if (caps.supported_resolutions.length > 0) {
        setResolution(caps.supported_resolutions[0]);
      }
      if (caps.supported_aspect_ratios.length > 0) {
        setAspectRatio((prev) =>
          caps.supported_aspect_ratios.includes(prev) ? prev : caps.supported_aspect_ratios[0],
        );
      }
      if (latestHistory.items.length > 0) {
        const latest = latestHistory.items[0];
        if (IN_FLIGHT_STATUSES.has(latest.status) || latest.media) {
          setActiveJob((prev) => prev ?? latest);
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load video capabilities.");
    }
  }, [accessToken]);

  const loadQuote = useCallback(async () => {
    if (!accessToken) return;
    try {
      const res = await fetchGenerationQuote(accessToken, {
        media_type: "video",
        duration_seconds: durationSeconds as 4 | 6 | 8,
        resolution: resolution as "480p" | "720p",
      });
      setQuote(res);
    } catch {
      // Surfacing occurs on generate / capabilities
    }
  }, [accessToken, durationSeconds, resolution]);

  useEffect(() => {
    void loadCapabilitiesAndResume();
  }, [loadCapabilitiesAndResume]);

  useEffect(() => {
    void loadQuote();
  }, [loadQuote]);

  const isJobInFlight = activeJob ? IN_FLIGHT_STATUSES.has(activeJob.status) : false;
  const activeJobId = activeJob?.id;

  useEffect(() => {
    if (!accessToken || !activeJobId || !isJobInFlight) return;

    const interval = window.setInterval(() => {
      void (async () => {
        try {
          const res = await fetchGenerationStatus(accessToken, activeJobId);
          setActiveJob(res.job);
          if (!IN_FLIGHT_STATUSES.has(res.job.status)) {
            await refreshUserState();
            await loadQuote();
            await loadCapabilitiesAndResume();
            setIdempotencyKey(generateIdempotencyKey());
          }
        } catch (err) {
          setErrorMsg(err instanceof Error ? err.message : "Failed to poll video status.");
        }
      })();
    }, 2000);

    return () => window.clearInterval(interval);
  }, [accessToken, activeJobId, isJobInFlight, loadCapabilitiesAndResume, loadQuote, refreshUserState]);

  const handleAnalyzePrompt = async () => {
    if (!accessToken || prompt.trim().length < 3) return;
    setAnalyzingPrompt(true);
    setErrorMsg(null);
    try {
      const res = await analyzePromptText(accessToken, prompt.trim());
      setAnalysis(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Prompt analysis failed.");
    } finally {
      setAnalyzingPrompt(false);
    }
  };

  const handleGenerate = async () => {
    if (!accessToken || mode !== "t2v") return;
    if (prompt.trim().length < 3) {
      setErrorMsg("Prompt must be at least 3 characters long.");
      return;
    }

    setSubmitting(true);
    setErrorMsg(null);
    try {
      const created = await createVideoGeneration(
        accessToken,
        {
          prompt: prompt.trim(),
          negative_prompt: negativePrompt.trim() ? negativePrompt.trim() : null,
          duration_seconds: durationSeconds,
          resolution,
          aspect_ratio: aspectRatio,
          project_id: selectedProjectId || userState?.default_project?.id || null,
        },
        idempotencyKey,
      );
      setActiveJob(created.job);
      await refreshUserState();
      await loadQuote();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not enqueue video generation.");
      setIdempotencyKey(generateIdempotencyKey());
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancelQueued = async () => {
    if (!accessToken || !activeJob) return;
    setCancelling(true);
    setErrorMsg(null);
    try {
      const res = await cancelGenerationJob(accessToken, activeJob.id);
      setActiveJob(res.job);
      await refreshUserState();
      await loadQuote();
      setIdempotencyKey(generateIdempotencyKey());
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not cancel job.");
    } finally {
      setCancelling(false);
    }
  };

  const handleDownload = async () => {
    if (!accessToken || !activeJob?.media) return;
    setDownloading(true);
    setErrorMsg(null);
    try {
      const dl = await fetchMediaDownloadUrl(accessToken, activeJob.media.id);
      const anchor = document.createElement("a");
      anchor.href = dl.download_url;
      anchor.download = dl.filename;
      anchor.rel = "noopener noreferrer";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not generate signed MP4 link.");
    } finally {
      setDownloading(false);
    }
  };

  const videoWallet = userState?.wallets.video;
  const providerReady = capabilities?.is_configured ?? false;
  const disableSubmit =
    submitting ||
    isJobInFlight ||
    !providerReady ||
    prompt.trim().length < 3 ||
    (quote ? !quote.can_afford || !quote.quota_available : false);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Studio"
        title="Video Studio"
        description="Generate AI MP4 videos from multilingual prompts on Hugging Face ZeroGPU with persistent queue tracking and private cloud saving."
        actions={
          <span className="inline-flex items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/90 px-3 py-1 text-xs text-zinc-200">
            <Coins className="h-3.5 w-3.5 text-indigo-400" />
            <span className="font-mono">{videoWallet ? videoWallet.balance : "—"}</span>
            <span className="text-zinc-400">video credits</span>
          </span>
        }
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
          <Video className="h-4 w-4 text-indigo-400" />
          <span>Text-to-Video</span>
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
          <span className="rounded-full border border-zinc-700 px-1.5 py-0.5 text-[10px] text-zinc-400">
            Soon
          </span>
        </button>
      </div>

      {capabilities && !capabilities.is_configured && (
        <div className="flex items-start gap-3 rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4 text-xs text-amber-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div>
            <p className="font-semibold">{capabilities.provider_message}</p>
            <p className="mt-1 text-amber-200/80">
              Set <code className="font-mono">HF_TOKEN</code> and{" "}
              <code className="font-mono">HF_VIDEO_SPACE</code> in{" "}
              <code className="font-mono">backend/.env</code> and restart the backend server.
            </p>
          </div>
        </div>
      )}

      {errorMsg && (
        <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <span>{errorMsg}</span>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Controls Column */}
        <SurfaceCard className="space-y-5 p-6 lg:col-span-5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-zinc-100">
              {mode === "t2v" ? "Text-to-Video Controls" : "Image-to-Video Controls"}
            </h2>
            {mode === "i2v" ? (
              <ComingSoonBadge label="Phase 7 · Coming soon" />
            ) : (
              <span className="truncate rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                {capabilities?.model_id || "Wan2.2 ZeroGPU"}
              </span>
            )}
          </div>

          {mode === "i2v" ? (
            <div className="space-y-4">
              <div className="flex cursor-not-allowed flex-col items-center justify-center rounded-xl border border-dashed border-zinc-800 bg-zinc-950/60 px-4 py-8 text-center opacity-75">
                <Upload className="h-5 w-5 text-zinc-500" />
                <p className="mt-2 text-xs text-zinc-300">
                  Signed reference image upload &amp; Image-to-Video launch in Phase 7 (max 10 MB)
                </p>
                <div className="mt-2">
                  <ComingSoonBadge label="Coming soon" />
                </div>
              </div>
              <DisabledActionButton
                label="Animate Image (Phase 7)"
                icon={Sparkles}
                variant="primary"
                fullWidth
              />
            </div>
          ) : (
            <>
              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <label htmlFor="video-prompt" className="text-xs font-medium text-zinc-300">
                    Prompt Input
                  </label>
                  <button
                    type="button"
                    disabled={analyzingPrompt || prompt.trim().length < 3}
                    onClick={() => void handleAnalyzePrompt()}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-400 hover:text-indigo-300 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <Globe className="h-3 w-3" />
                    <span>{analyzingPrompt ? "Checking..." : "Analyze language & safety"}</span>
                  </button>
                </div>
                <textarea
                  id="video-prompt"
                  rows={4}
                  value={prompt}
                  maxLength={1500}
                  onChange={(e) => {
                    setPrompt(e.target.value);
                    setAnalysis(null);
                    setIdempotencyKey(generateIdempotencyKey());
                  }}
                  placeholder="Describe your scene and camera movement (English, Hindi, Hinglish supported)..."
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3.5 py-2.5 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-indigo-500/60 focus:outline-none"
                />
                <div className="mt-1 flex items-center justify-between text-[11px] text-zinc-500">
                  <span>Prompts are sent to the configured third-party AI inference providers</span>
                  <span className="font-mono">{prompt.length} / 1500</span>
                </div>
              </div>

              {analysis && (
                <div className="space-y-1.5 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-zinc-400">
                      Detected:{" "}
                      <strong className="text-zinc-200">{analysis.detected_language_name}</strong>{" "}
                      <code className="text-zinc-500">({analysis.detected_language})</code>
                    </span>
                    <span
                      className={`font-medium ${
                        analysis.is_safe ? "text-emerald-400" : "text-rose-400"
                      }`}
                    >
                      {analysis.is_safe ? "Safe" : analysis.moderation_reason || "Blocked"}
                    </span>
                  </div>
                  {analysis.was_translated && (
                    <p className="text-[11px] text-zinc-400">
                      Normalized English: <span className="text-zinc-200">{analysis.normalized_prompt}</span>
                    </p>
                  )}
                </div>
              )}

              <div>
                <label
                  htmlFor="video-negative-prompt"
                  className="mb-1.5 block text-xs font-medium text-zinc-300"
                >
                  Negative Prompt (Optional)
                </label>
                <input
                  id="video-negative-prompt"
                  type="text"
                  maxLength={1000}
                  value={negativePrompt}
                  onChange={(e) => {
                    setNegativePrompt(e.target.value);
                    setIdempotencyKey(generateIdempotencyKey());
                  }}
                  placeholder="Optional artifacts to avoid (e.g. blurry, text watermark, jittery)"
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3.5 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-indigo-500/60 focus:outline-none"
                />
              </div>

              {/* Duration, Quality, Aspect Ratio — ONLY Space-verified options */}
              <div className="grid gap-3 sm:grid-cols-3">
                <div>
                  <label htmlFor="video-duration" className="mb-1.5 block text-xs font-medium text-zinc-300">
                    Duration
                  </label>
                  <select
                    id="video-duration"
                    value={durationSeconds}
                    onChange={(e) => {
                      setDurationSeconds(Number(e.target.value));
                      setIdempotencyKey(generateIdempotencyKey());
                    }}
                    className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3 py-2 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                  >
                    {(capabilities?.supported_durations ?? [4]).map((d) => (
                      <option key={d} value={d}>
                        {d} seconds
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="video-quality" className="mb-1.5 block text-xs font-medium text-zinc-300">
                    Quality
                  </label>
                  <select
                    id="video-quality"
                    value={resolution}
                    onChange={(e) => {
                      setResolution(e.target.value);
                      setIdempotencyKey(generateIdempotencyKey());
                    }}
                    className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3 py-2 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                  >
                    {(capabilities?.supported_resolutions ?? ["480p"]).map((resOpt) => (
                      <option key={resOpt} value={resOpt}>
                        {resOpt}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="video-aspect" className="mb-1.5 block text-xs font-medium text-zinc-300">
                    Aspect Ratio
                  </label>
                  <select
                    id="video-aspect"
                    value={aspectRatio}
                    onChange={(e) => {
                      setAspectRatio(e.target.value);
                      setIdempotencyKey(generateIdempotencyKey());
                    }}
                    className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3 py-2 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                  >
                    {(capabilities?.supported_aspect_ratios ?? ["16:9", "9:16", "1:1"]).map((r) => (
                      <option key={r} value={r}>
                        {r}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <p className="flex items-start gap-2 rounded-xl border border-zinc-800/80 bg-zinc-950/50 p-3 text-[11px] text-zinc-400">
                <SlidersHorizontal className="mt-0.5 h-3.5 w-3.5 shrink-0 text-indigo-400" />
                <span>
                  Connected Space supports <strong>4s @ 480p</strong> in{" "}
                  <strong>16:9, 9:16, 1:1</strong> (~
                  {capabilities?.estimated_gpu_seconds ?? 40}s ZeroGPU per clip). 6s/8s and 720p are
                  excluded because this Space caps clips at 5s / 480p. Target under 2 min; free
                  queues can vary.
                </span>
              </p>

              <div className="space-y-1.5 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3 text-xs text-zinc-400">
                <label
                  htmlFor="video-project-select"
                  className="inline-flex items-center gap-2 font-medium text-zinc-200"
                >
                  <FolderKanban className="h-3.5 w-3.5 text-indigo-400" />
                  <span>Target Project</span>
                </label>
                <select
                  id="video-project-select"
                  value={selectedProjectId}
                  onChange={(e) => setSelectedProjectId(e.target.value)}
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                >
                  {projects.length > 0 ? (
                    projects.map((proj) => (
                      <option key={proj.id} value={proj.id}>
                        {proj.title}
                        {proj.is_default ? " (Default)" : ""}
                      </option>
                    ))
                  ) : (
                    <option value="">
                      {userState?.default_project?.title || "My First Project"}
                    </option>
                  )}
                </select>
              </div>

              {/* Credit Cost Preview */}
              <div className="rounded-xl border border-zinc-800 bg-zinc-950/80 px-4 py-3">
                <div className="flex items-center justify-between">
                  <div>
                    <p className="text-xs font-medium text-zinc-200">Credit Cost Preview</p>
                    <p className="text-[11px] text-zinc-500">
                      App daily video quota:{" "}
                      {quote
                        ? `${quote.daily_used} / ${quote.daily_limit}`
                        : capabilities
                          ? `${capabilities.daily_video_used} / ${capabilities.daily_video_limit}`
                          : "—"}
                    </p>
                  </div>
                  <div className="text-right">
                    <span className="font-mono text-sm font-semibold text-zinc-100">
                      {quote ? `${quote.credit_cost} credits` : "10 credits"}
                    </span>
                    {quote && (
                      <p className="text-[11px] text-zinc-500">
                        After: <span className="font-mono">{quote.balance_after}</span>
                      </p>
                    )}
                  </div>
                </div>
                {quote?.reason && (
                  <p className="mt-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs font-medium text-rose-300">
                    {quote.reason}
                  </p>
                )}
              </div>

              <button
                type="button"
                disabled={disableSubmit}
                onClick={() => void handleGenerate()}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-indigo-500 to-violet-600 px-5 py-3 text-sm font-medium text-white shadow-sm transition hover:from-indigo-400 hover:to-violet-500 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {submitting || isJobInFlight ? (
                  <RefreshCw className="h-4 w-4 animate-spin" />
                ) : (
                  <Sparkles className="h-4 w-4" />
                )}
                <span>
                  {submitting
                    ? "Reserving credits..."
                    : isJobInFlight
                      ? activeJob?.status_label || "Processing..."
                      : "Generate Video"}
                </span>
              </button>
            </>
          )}
        </SurfaceCard>

        {/* Real Progress Status + Video Preview Column */}
        <div className="space-y-6 lg:col-span-7">
          <SurfaceCard className="p-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
                <Activity className="h-4 w-4 text-indigo-400" />
                <span>Real Progress Status</span>
              </div>
              <div className="flex items-center gap-2">
                {activeJob &&
                  (activeJob.status === "preparing_prompt" ||
                    activeJob.status === "waiting_in_queue") && (
                    <button
                      type="button"
                      disabled={cancelling}
                      onClick={() => void handleCancelQueued()}
                      className="inline-flex items-center gap-1 rounded-full border border-zinc-700 bg-zinc-800 px-2.5 py-1 text-[11px] font-medium text-zinc-200 hover:bg-zinc-700 disabled:opacity-50"
                    >
                      <X className="h-3 w-3" />
                      <span>{cancelling ? "Cancelling..." : "Cancel & Refund"}</span>
                    </button>
                  )}
                <span className="rounded-full border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-200">
                  {activeJob ? activeJob.status_label : "Idle (no active job)"}
                </span>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap gap-2">
              {REAL_STATUS_STEPS.map((step) => {
                const isCurrent = activeJob?.status === step.key;
                return (
                  <span
                    key={step.key}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs ${
                      isCurrent
                        ? step.key === "failed"
                          ? "border-rose-500/40 bg-rose-500/15 font-medium text-rose-200"
                          : step.key === "completed"
                            ? "border-emerald-500/40 bg-emerald-500/15 font-medium text-emerald-200"
                            : "border-indigo-500/40 bg-indigo-500/15 font-medium text-indigo-200"
                        : "border-zinc-800 bg-zinc-950/70 text-zinc-500"
                    }`}
                  >
                    {isCurrent && step.key === "completed" && <CheckCircle2 className="h-3.5 w-3.5" />}
                    {isCurrent && step.key === "failed" && <AlertCircle className="h-3.5 w-3.5" />}
                    {isCurrent && IN_FLIGHT_STATUSES.has(step.key) && (
                      <RefreshCw className="h-3 w-3 animate-spin" />
                    )}
                    <span>{step.label}</span>
                  </span>
                );
              })}
            </div>

            {activeJob && (
              <div className="mt-4 space-y-1.5 border-t border-zinc-800/80 pt-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2 text-zinc-400">
                  <span>
                    Language:{" "}
                    <strong className="text-zinc-200">
                      {activeJob.detected_language || "—"}
                    </strong>
                  </span>
                  <span className="font-mono">
                    {activeJob.duration_ms != null
                      ? `Completed in ${(activeJob.duration_ms / 1000).toFixed(1)}s`
                      : "Job persists across browser refresh"}
                  </span>
                </div>
                {activeJob.normalized_prompt &&
                  activeJob.normalized_prompt !== activeJob.original_prompt && (
                    <p className="text-[11px] text-zinc-400">
                      Normalized prompt:{" "}
                      <span className="text-zinc-200">{activeJob.normalized_prompt}</span>
                    </p>
                  )}
                {(activeJob.status === "failed" || activeJob.status === "cancelled") && (
                  <p className="text-rose-300">
                    {activeJob.error_message || "Generation did not complete."}{" "}
                    {activeJob.refunded ? `(${activeJob.credit_cost} credits refunded)` : ""}
                  </p>
                )}
              </div>
            )}
          </SurfaceCard>

          <SurfaceCard className="space-y-4 p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-zinc-100">Video Preview</h2>
                <p className="text-xs text-zinc-500">
                  Private Supabase Storage signed MP4 playback
                </p>
              </div>
              {activeJob?.media ? (
                <button
                  type="button"
                  disabled={downloading}
                  onClick={() => void handleDownload()}
                  className="inline-flex items-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-4 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-50"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>{downloading ? "Signing..." : "Download MP4"}</span>
                </button>
              ) : (
                <button
                  type="button"
                  disabled
                  className="inline-flex cursor-not-allowed items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-900/70 px-4 py-2 text-xs font-medium text-zinc-500 opacity-70"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>Download MP4</span>
                </button>
              )}
            </div>

            {activeJob?.media?.preview_url ? (
              <div className="space-y-3">
                <div className="overflow-hidden rounded-xl border border-zinc-800 bg-black">
                  <video
                    src={activeJob.media.preview_url}
                    controls
                    playsInline
                    preload="metadata"
                    className="mx-auto max-h-[480px] w-full"
                  />
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-zinc-400">
                  <span>
                    {activeJob.media.width}×{activeJob.media.height} ·{" "}
                    {activeJob.media.aspect_ratio} ·{" "}
                    {activeJob.media.duration_seconds ? `${activeJob.media.duration_seconds}s · ` : ""}
                    {formatBytes(activeJob.media.file_size_bytes)}
                  </span>
                  <div className="flex items-center gap-3">
                    <Link
                      to="/app/creations"
                      className="font-medium text-indigo-400 hover:text-indigo-300"
                    >
                      Open My Creations
                    </Link>
                    <Link
                      to="/app/history"
                      className="font-medium text-zinc-300 hover:text-zinc-100"
                    >
                      View History
                    </Link>
                  </div>
                </div>
              </div>
            ) : isJobInFlight && activeJob ? (
              <GenerationProgressPanel job={activeJob} kind="video" />
            ) : (
              <EmptyStateCard
                icon={Film}
                badge={activeJob ? activeJob.status_label : "Ready for Text-to-Video"}
                title="No video generated yet"
                description="Submit a prompt to generate a 4-second 480p MP4 clip saved automatically to private Supabase Storage."
              />
            )}
          </SurfaceCard>
        </div>
      </div>
    </div>
  );
}
