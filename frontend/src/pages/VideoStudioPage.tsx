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
  KeyRound,
  RefreshCw,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Upload,
  Video,
  Volume2,
  Wand2,
  X,
} from "lucide-react";
import { EmptyStateCard, PageHeader, SurfaceCard } from "../components/ui";
import { GenerationProgressPanel } from "../components/GenerationProgressPanel";
import { useAuth } from "../context/AuthContext";
import {
  analyzePromptText,
  cancelGenerationJob,
  createVideoGeneration,
  createVideoI2VGeneration,
  enhancePromptText,
  fetchGenerationsHistory,
  fetchGenerationQuote,
  fetchGenerationStatus,
  fetchMediaDownloadUrl,
  fetchVideoCapabilities,
  fetchVideoI2VCapabilities,
  type GenerationJobOut,
  type PromptAnalysisResponse,
  type PromptEnhanceResponse,
  type QuoteResponse,
  type VideoCapabilitiesResponse,
  type VideoI2VCapabilitiesResponse,
} from "../lib/api";
import { fetchProjects, type ProjectOut } from "../lib/projectsApi";
import { formatBytes } from "../lib/format";

type VideoMode = "t2v" | "i2v";
type VideoEngine = "wan" | "ltx";

const LTX_UPSCALE_RATIOS = new Set(["1:1", "3:2", "2:3"]);
const LTX_DEFAULT_RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"] as const;
const WAN_DEFAULT_RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4"] as const;

const LTX_RATIO_VALUES: Record<string, number> = {
  "16:9": 16 / 9,
  "9:16": 9 / 16,
  "1:1": 1,
  "4:3": 4 / 3,
  "3:4": 3 / 4,
  "3:2": 3 / 2,
  "2:3": 2 / 3,
};

const LTX_PIXEL_MAP: Record<string, Record<string, string>> = {
  "512p": {
    "16:9": "896×512",
    "9:16": "512×896",
    "1:1": "512×512",
    "4:3": "768×576",
    "3:4": "576×768",
    "3:2": "768×512",
    "2:3": "512×768",
  },
  "720p": {
    "16:9": "1280×704",
    "9:16": "704×1280",
    "1:1": "768×768",
    "4:3": "1024×768",
    "3:4": "768×1024",
    "3:2": "1152×768",
    "2:3": "768×1152",
  },
  "1024p_upscaled": {
    "1:1": "1024×1024",
    "3:2": "1536×1024",
    "2:3": "1024×1536",
  },
};

function detectClosestLtxRatio(width: number, height: number): string {
  if (width <= 0 || height <= 0) return "1:1";
  const target = width / height;
  let best = "1:1";
  let bestDiff = Number.POSITIVE_INFINITY;
  for (const ratio of LTX_DEFAULT_RATIOS) {
    const diff = Math.abs(Math.log(target / LTX_RATIO_VALUES[ratio]));
    if (diff < bestDiff) {
      bestDiff = diff;
      best = ratio;
    }
  }
  return best;
}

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
  const [engine, setEngine] = useState<VideoEngine>("wan");
  const [prompt, setPrompt] = useState("");
  const [negativePrompt, setNegativePrompt] = useState("");
  const [durationSeconds, setDurationSeconds] = useState<number>(4);
  const [resolution, setResolution] = useState<string>("480p");
  const [aspectRatio, setAspectRatio] = useState<string>("16:9");
  const [i2vAspectRatio, setI2VAspectRatio] = useState<string>("auto");
  const [detectedUploadRatio, setDetectedUploadRatio] = useState<string | null>(null);
  const [steps, setSteps] = useState<number>(4);
  const [guidancePreset, setGuidancePreset] = useState<"balanced" | "medium" | "strong">("balanced");
  const [idempotencyKey, setIdempotencyKey] = useState(() => generateIdempotencyKey());

  const [capabilities, setCapabilities] = useState<VideoCapabilitiesResponse | null>(null);
  const [i2vCapabilities, setI2VCapabilities] = useState<VideoI2VCapabilitiesResponse | null>(null);
  const [loadingCaps, setLoadingCaps] = useState(false);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadPreviewUrl, setUploadPreviewUrl] = useState<string | null>(null);
  const [confirmImageRights, setConfirmImageRights] = useState(false);

  const [quote, setQuote] = useState<QuoteResponse | null>(null);
  const [analysis, setAnalysis] = useState<PromptAnalysisResponse | null>(null);
  const [analyzingPrompt, setAnalyzingPrompt] = useState(false);
  const [enhanceResult, setEnhanceResult] = useState<PromptEnhanceResponse | null>(null);
  const [enhancingPrompt, setEnhancingPrompt] = useState(false);
  const [enhancedPreviewText, setEnhancedPreviewText] = useState("");
  const [useEnhancedPrompt, setUseEnhancedPrompt] = useState(false);

  const [activeJob, setActiveJob] = useState<GenerationJobOut | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [projects, setProjects] = useState<ProjectOut[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");

  useEffect(() => {
    return () => {
      if (uploadPreviewUrl) {
        URL.revokeObjectURL(uploadPreviewUrl);
      }
    };
  }, [uploadPreviewUrl]);

  const loadCapabilitiesAndResume = useCallback(async () => {
    if (!accessToken) return;
    setLoadingCaps(true);
    setErrorMsg(null);

    const t2vPromise = fetchVideoCapabilities(accessToken)
      .then((caps) => {
        setCapabilities(caps);
        if (engine === "wan" && caps.supported_durations.length > 0) {
          setDurationSeconds((prev) =>
            caps.supported_durations.includes(prev) ? prev : caps.supported_durations[0],
          );
        }
        if (engine === "wan" && caps.supported_resolutions.length > 0) {
          setResolution((prev) =>
            caps.supported_resolutions.includes(prev) ? prev : caps.supported_resolutions[0],
          );
        }
        if (engine === "wan" && caps.supported_aspect_ratios.length > 0) {
          setAspectRatio((prev) =>
            caps.supported_aspect_ratios.includes(prev) ? prev : caps.supported_aspect_ratios[0],
          );
        }
      })
      .catch((err: unknown) => {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load video capabilities.");
      });

    const i2vPromise = fetchVideoI2VCapabilities(accessToken)
      .then((i2vCaps) => {
        setI2VCapabilities(i2vCaps);
      })
      .catch(() => {
        // Optional secondary endpoint error handled when switching to I2V tab
      });

    const historyPromise = fetchGenerationsHistory(accessToken, { media_type: "video", limit: 1 })
      .then((latestHistory) => {
        if (latestHistory.items.length > 0) {
          const latest = latestHistory.items[0];
          if (IN_FLIGHT_STATUSES.has(latest.status) || latest.media) {
            setActiveJob((prev) => prev ?? latest);
          }
        }
      })
      .catch(() => {
        // Non-blocking history lookup
      });

    const projectsPromise = fetchProjects(accessToken)
      .then((projectRes) => {
        setProjects(projectRes.items);
        setSelectedProjectId((prev) => {
          if (prev && projectRes.items.some((p) => p.id === prev)) return prev;
          return (
            projectRes.items.find((p) => p.is_default)?.id ?? projectRes.items[0]?.id ?? ""
          );
        });
      })
      .catch(() => {
        // Default project fallback remains active
      });

    await Promise.all([t2vPromise, i2vPromise, historyPromise, projectsPromise]);
    setLoadingCaps(false);
  }, [accessToken, engine]);

  const effectiveLtxRatio =
    mode === "i2v"
      ? i2vAspectRatio === "auto"
        ? detectedUploadRatio
        : i2vAspectRatio
      : aspectRatio;
  const canUse1024pUpscaled =
    engine === "ltx" &&
    Boolean(effectiveLtxRatio && LTX_UPSCALE_RATIOS.has(effectiveLtxRatio));

  useEffect(() => {
    if (engine === "ltx") {
      if (durationSeconds !== 2 && durationSeconds !== 3 && durationSeconds !== 4) {
        setDurationSeconds(4);
      }
      if (
        resolution !== "512p" &&
        resolution !== "720p" &&
        resolution !== "1024p_upscaled"
      ) {
        setResolution("720p");
      } else if (resolution === "1024p_upscaled" && !canUse1024pUpscaled) {
        setResolution("720p");
      }
    } else {
      if (durationSeconds !== 3 && durationSeconds !== 4 && durationSeconds !== 6 && durationSeconds !== 8) {
        setDurationSeconds(4);
      }
      if (resolution !== "480p") {
        setResolution("480p");
      }
      const allowedWanRatios = capabilities?.supported_aspect_ratios ?? [...WAN_DEFAULT_RATIOS];
      if (!allowedWanRatios.includes(aspectRatio)) {
        setAspectRatio(allowedWanRatios[0] ?? "16:9");
      }
    }
  }, [aspectRatio, canUse1024pUpscaled, capabilities, durationSeconds, engine, resolution]);

  const loadQuote = useCallback(async () => {
    if (!accessToken) return;
    setQuote(null);
    const quoteRes =
      engine === "ltx"
        ? resolution === "512p" || resolution === "720p" || resolution === "1024p_upscaled"
          ? resolution === "1024p_upscaled" && !canUse1024pUpscaled
            ? "720p"
            : resolution
          : "720p"
        : "480p";
    const quoteDur =
      engine === "ltx"
        ? ([2, 3, 4].includes(durationSeconds) ? durationSeconds : 4)
        : ([3, 4, 6, 8].includes(durationSeconds) ? durationSeconds : 4);
    const quoteRatio =
      engine === "ltx"
        ? mode === "i2v"
          ? i2vAspectRatio === "auto"
            ? detectedUploadRatio ?? "16:9"
            : i2vAspectRatio
          : aspectRatio
        : aspectRatio;
    try {
      const res = await fetchGenerationQuote(accessToken, {
        media_type: "video",
        engine,
        duration_seconds: quoteDur as 2 | 3 | 4 | 6 | 8,
        resolution: quoteRes as "480p" | "512p" | "720p" | "1024p_upscaled",
        aspect_ratio: quoteRatio,
        job_type: mode === "i2v" ? "image_to_video" : "text_to_video",
        steps: engine === "ltx" ? 4 : steps,
      });
      setQuote(res);
    } catch (err) {
      if (err instanceof Error && /failed to fetch/i.test(err.message)) {
        setErrorMsg(
          "Cannot reach backend API (http://127.0.0.1:8000). Check that uvicorn is running.",
        );
      }
    }
  }, [
    accessToken,
    aspectRatio,
    canUse1024pUpscaled,
    detectedUploadRatio,
    durationSeconds,
    engine,
    i2vAspectRatio,
    mode,
    resolution,
    steps,
  ]);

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
      const res = await analyzePromptText(accessToken, prompt.trim(), "video");
      setAnalysis(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Prompt analysis failed.");
    } finally {
      setAnalyzingPrompt(false);
    }
  };

  const handleEnhancePrompt = async () => {
    if (!accessToken || prompt.trim().length < 3) return;
    setEnhancingPrompt(true);
    setErrorMsg(null);
    try {
      const res = await enhancePromptText(
        accessToken,
        prompt.trim(),
        mode === "i2v" ? "image_to_video" : "text_to_video",
      );
      setEnhanceResult(res);
      setEnhancedPreviewText(res.enhanced_prompt);
      setUseEnhancedPrompt(res.is_safe);
      setIdempotencyKey(generateIdempotencyKey());
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Prompt enhancement failed.");
    } finally {
      setEnhancingPrompt(false);
    }
  };

  const resolvedGuidanceScales = (): { g1: number; g2: number } => {
    if (guidancePreset === "medium") {
      return { g1: 1.0, g2: 2.0 };
    }
    if (guidancePreset === "strong") {
      return { g1: 1.5, g2: 3.5 };
    }
    return { g1: 1.0, g2: 1.0 };
  };

  const handleFileSelected = (file: File | null) => {
    setErrorMsg(null);
    if (!file) {
      if (uploadPreviewUrl) URL.revokeObjectURL(uploadPreviewUrl);
      setUploadFile(null);
      setUploadPreviewUrl(null);
      setDetectedUploadRatio(null);
      return;
    }

    const allowedTypes = new Set(["image/png", "image/jpeg", "image/webp"]);
    if (!allowedTypes.has(file.type)) {
      setErrorMsg("Unsupported file type. Please upload a PNG, JPEG, or WebP image.");
      return;
    }
    const maxBytes = i2vCapabilities?.max_input_bytes ?? 10 * 1024 * 1024;
    if (file.size > maxBytes) {
      setErrorMsg("Uploaded image exceeds the 10 MB size limit.");
      return;
    }

    if (uploadPreviewUrl) URL.revokeObjectURL(uploadPreviewUrl);
    const nextUrl = URL.createObjectURL(file);
    setUploadFile(file);
    setUploadPreviewUrl(nextUrl);
    setDetectedUploadRatio(null);
    const probe = new window.Image();
    probe.onload = () => {
      if (probe.naturalWidth > 0 && probe.naturalHeight > 0) {
        setDetectedUploadRatio(detectClosestLtxRatio(probe.naturalWidth, probe.naturalHeight));
      }
    };
    probe.src = nextUrl;
    setIdempotencyKey(generateIdempotencyKey());
  };

  const handleGenerate = async () => {
    if (!accessToken) return;
    if (prompt.trim().length < 3) {
      setErrorMsg("Prompt must be at least 3 characters long.");
      return;
    }

    if (mode === "i2v") {
      if (!uploadFile) {
        setErrorMsg("Please upload a source PNG, JPEG, or WebP image to animate.");
        return;
      }
      if (!confirmImageRights) {
        setErrorMsg(
          "Please confirm you have permission to use this image and will not create misleading content of real people.",
        );
        return;
      }

      const { g1, g2 } = resolvedGuidanceScales();
      const enhancedOverride =
        useEnhancedPrompt && enhancedPreviewText.trim().length >= 3
          ? enhancedPreviewText.trim()
          : null;

      setSubmitting(true);
      setErrorMsg(null);
      const submitResolution =
        engine === "ltx"
          ? resolution === "1024p_upscaled" && !canUse1024pUpscaled
            ? "720p"
            : resolution
          : resolution;
      const submitDuration =
        engine === "ltx"
          ? ([2, 3, 4].includes(durationSeconds) ? durationSeconds : 4)
          : ([3, 4, 6, 8].includes(durationSeconds) ? durationSeconds : 4);
      try {
        const created = await createVideoI2VGeneration(
          accessToken,
          {
            imageFile: uploadFile,
            prompt: prompt.trim(),
            enhanced_prompt: enhancedOverride,
            negative_prompt:
              engine === "wan" && negativePrompt.trim() ? negativePrompt.trim() : null,
            engine,
            duration_seconds: submitDuration,
            resolution: submitResolution,
            aspect_ratio: engine === "ltx" ? i2vAspectRatio : "auto",
            steps: engine === "ltx" ? 4 : steps,
            guidance_scale: engine === "ltx" ? 1.0 : g1,
            guidance_scale_2: engine === "ltx" ? 1.0 : g2,
            confirm_image_rights: confirmImageRights,
            project_id: selectedProjectId || userState?.default_project?.id || null,
          },
          idempotencyKey,
        );
        setActiveJob(created.job);
        await refreshUserState();
        await loadQuote();
        await loadCapabilitiesAndResume();
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "Could not enqueue Image-to-Video generation.");
        setIdempotencyKey(generateIdempotencyKey());
      } finally {
        setSubmitting(false);
      }
      return;
    }

    const { g1, g2 } = resolvedGuidanceScales();
    const enhancedOverride =
      useEnhancedPrompt && enhancedPreviewText.trim().length >= 3
        ? enhancedPreviewText.trim()
        : null;

    setSubmitting(true);
    setErrorMsg(null);
    const submitResolution =
      engine === "ltx"
        ? resolution === "1024p_upscaled" && !canUse1024pUpscaled
          ? "720p"
          : resolution
        : resolution;
    const submitDuration =
      engine === "ltx"
        ? ([2, 3, 4].includes(durationSeconds) ? durationSeconds : 4)
        : ([3, 4, 6, 8].includes(durationSeconds) ? durationSeconds : 4);
    try {
      const created = await createVideoGeneration(
        accessToken,
        {
          prompt: prompt.trim(),
          enhanced_prompt: enhancedOverride,
          negative_prompt:
            engine === "wan" && negativePrompt.trim() ? negativePrompt.trim() : null,
          engine,
          duration_seconds: submitDuration,
          resolution: submitResolution,
          aspect_ratio: aspectRatio,
          steps: engine === "ltx" ? 4 : steps,
          guidance_scale: engine === "ltx" ? 1.0 : g1,
          guidance_scale_2: engine === "ltx" ? 1.0 : g2,
          project_id: selectedProjectId || userState?.default_project?.id || null,
        },
        idempotencyKey,
      );
      setActiveJob(created.job);
      await refreshUserState();
      await loadQuote();
      await loadCapabilitiesAndResume();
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
  const activeWanCaps = mode === "i2v" ? i2vCapabilities : capabilities;
  const activeLtxCaps = (mode === "i2v" ? i2vCapabilities?.ltx : capabilities?.ltx) ?? null;
  const activeCaps = activeWanCaps;
  const activeEngineCaps = engine === "ltx" ? activeLtxCaps : activeWanCaps;
  const ltxDur = [2, 3, 4].includes(durationSeconds) ? durationSeconds : 4;
  const wanDur = [3, 4, 6, 8].includes(durationSeconds) ? durationSeconds : 4;
  const ltxRes =
    resolution === "512p"
      ? "512p"
      : resolution === "1024p_upscaled" && canUse1024pUpscaled
        ? "1024p_upscaled"
        : "720p";
  const ltxDurationCosts = activeLtxCaps?.credit_costs_by_duration?.[String(ltxDur)];
  const ltxDurationGpus = activeLtxCaps?.gpu_seconds_by_duration?.[String(ltxDur)];
  const expectedPricingKey =
    engine === "ltx"
      ? `video_${ltxDur}s_${ltxRes}_audio`
      : `video_${wanDur}s_${resolution}`;
  const activeQuote = quote && quote.pricing_key === expectedPricingKey ? quote : null;
  const defaultLtxCost = (d: number, r: string): number => {
    const capVal = activeLtxCaps?.credit_costs_by_duration?.[String(d)]?.[r];
    if (typeof capVal === "number") return capVal;
    if (d === 2) return r === "512p" ? 8 : r === "720p" ? 12 : 14;
    if (d === 3) return r === "512p" ? 12 : r === "720p" ? 16 : 18;
    return r === "512p" ? 15 : 20;
  };
  const fallbackCost =
    engine === "ltx"
      ? defaultLtxCost(ltxDur, ltxRes)
      : wanDur === 3
        ? 8
        : wanDur === 8
          ? 20
          : wanDur === 6
            ? 15
            : 10;
  const providerReady = activeEngineCaps?.is_configured ?? false;
  const usingPersonalToken = Boolean(
    activeQuote?.using_personal_hf_token ?? activeCaps?.using_personal_hf_token,
  );
  const disableSubmit =
    submitting ||
    isJobInFlight ||
    !providerReady ||
    prompt.trim().length < 3 ||
    (mode === "i2v" && (!uploadFile || !confirmImageRights)) ||
    (activeQuote ? !activeQuote.can_afford || !activeQuote.quota_available : false);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Studio"
        title="Video Studio"
        description="Generate AI MP4 videos from prompts or starting images on Hugging Face ZeroGPU with fail-closed safety and private cloud saving."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {usingPersonalToken && (
              <Link
                to="/app/settings"
                className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs text-emerald-300 transition hover:bg-emerald-500/20"
              >
                <KeyRound className="h-3.5 w-3.5" />
                <span>Personal HF Token</span>
              </Link>
            )}
            <span className="inline-flex items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/90 px-3 py-1 text-xs text-zinc-200">
              <Coins className="h-3.5 w-3.5 text-indigo-400" />
              <span className="font-mono">{videoWallet ? videoWallet.balance : "—"}</span>
              <span className="text-zinc-400">video credits</span>
            </span>
          </div>
        }
      />

      {/* Mode Switcher */}
      <div className="inline-flex rounded-xl border border-zinc-800 bg-zinc-900/80 p-1">
        <button
          type="button"
          onClick={() => {
            setMode("t2v");
            setErrorMsg(null);
            setIdempotencyKey(generateIdempotencyKey());
          }}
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
          onClick={() => {
            setMode("i2v");
            setErrorMsg(null);
            setIdempotencyKey(generateIdempotencyKey());
          }}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-medium transition sm:text-sm ${
            mode === "i2v"
              ? "bg-zinc-800 text-zinc-50 shadow-xs"
              : "text-zinc-400 hover:text-zinc-100"
          }`}
        >
          <Upload className="h-4 w-4 text-indigo-400" />
          <span>Image-to-Video</span>
        </button>
      </div>

      {activeEngineCaps && !activeEngineCaps.is_configured && (
        <div className="flex items-start gap-3 rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4 text-xs text-amber-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div>
            <p className="font-semibold">{activeEngineCaps.provider_message}</p>
            <p className="mt-1 text-amber-200/80">
              Ensure <code className="font-mono">HF_TOKEN</code>,{" "}
              <code className="font-mono">
                {engine === "ltx"
                  ? "HF_LTX_VIDEO_SPACE"
                  : mode === "i2v"
                    ? "HF_I2V_SPACE"
                    : "HF_VIDEO_SPACE"}
              </code>
              {mode === "i2v" ? ", and Cloudflare vision safety credentials" : ""} are set in{" "}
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
            <span className="truncate rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
              {activeEngineCaps?.model_id ||
                (engine === "ltx"
                  ? "Upsampler/ltx-video"
                  : mode === "i2v"
                    ? "zerogpu-aoti/wan2-2-fp8da-aoti-faster"
                    : "Upsampler/wan-2-2-14b-text-to-video")}
            </span>
          </div>

          {/* Model Engine Switcher: Wan 2.2 (Silent) vs LTX-2.3 (With Audio + 720p) */}
          <div className="space-y-1.5">
            <span className="block text-xs font-medium text-zinc-300">Video Model &amp; Sound</span>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <button
                type="button"
                onClick={() => {
                  setEngine("wan");
                  setDurationSeconds((prev) => (prev === 2 ? 3 : prev));
                  setResolution("480p");
                  setErrorMsg(null);
                  setIdempotencyKey(generateIdempotencyKey());
                }}
                className={`rounded-xl border px-3 py-2.5 text-left text-xs transition ${
                  engine === "wan"
                    ? "border-indigo-500/70 bg-indigo-500/15 text-indigo-100 shadow-xs"
                    : "border-zinc-800 bg-zinc-950/70 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                }`}
              >
                <span className="block font-semibold text-zinc-100">Wan 2.2 (Silent)</span>
                <span className="mt-0.5 block text-[10px] text-zinc-400">
                  3s–8s @ 480p · 8–20 cr
                </span>
              </button>
              <button
                type="button"
                onClick={() => {
                  setEngine("ltx");
                  setDurationSeconds((prev) => ([2, 3, 4].includes(prev) ? prev : 4));
                  setResolution((prev) =>
                    prev === "512p" || prev === "720p" || prev === "1024p_upscaled"
                      ? prev
                      : "720p",
                  );
                  setErrorMsg(null);
                  setIdempotencyKey(generateIdempotencyKey());
                }}
                className={`rounded-xl border px-3 py-2.5 text-left text-xs transition ${
                  engine === "ltx"
                    ? "border-indigo-500/70 bg-indigo-500/15 text-indigo-100 shadow-xs"
                    : "border-zinc-800 bg-zinc-950/70 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                }`}
              >
                <span className="inline-flex items-center gap-1.5 font-semibold text-zinc-100">
                  <Volume2 className="h-3.5 w-3.5 text-emerald-400" />
                  <span>LTX-2.3 (With Audio)</span>
                </span>
                <span className="mt-0.5 block text-[10px] text-zinc-400">
                  2s/3s/4s · 512p–1024p · 8–20 cr
                </span>
              </button>
            </div>
          </div>

          {mode === "i2v" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-zinc-300">
                  Starting Frame Image (PNG, JPEG, WebP · max 10 MB)
                </span>
                {uploadFile && (
                  <button
                    type="button"
                    onClick={() => handleFileSelected(null)}
                    className="inline-flex items-center gap-1 text-[11px] text-rose-400 hover:text-rose-300"
                  >
                    <X className="h-3 w-3" />
                    <span>Clear</span>
                  </button>
                )}
              </div>

              {uploadPreviewUrl && uploadFile ? (
                <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950 p-2">
                  <img
                    src={uploadPreviewUrl}
                    alt="Uploaded starting frame preview"
                    className="mx-auto max-h-48 w-full rounded-lg object-contain"
                  />
                  <p className="mt-1.5 truncate text-center text-[11px] text-zinc-400">
                    {uploadFile.name} · {formatBytes(uploadFile.size)}{" "}
                    {engine === "ltx"
                      ? `(detected ~${detectedUploadRatio ?? "auto"} ratio · LTX Audio)`
                      : "(480p aspect auto-matched)"}
                  </p>
                </div>
              ) : (
                <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-zinc-700 bg-zinc-950/60 px-4 py-6 text-center transition hover:border-indigo-500/60 hover:bg-zinc-900/60">
                  <Upload className="h-5 w-5 text-indigo-400" />
                  <span className="mt-2 text-xs font-medium text-zinc-200">
                    Choose an image to animate
                  </span>
                  <span className="mt-1 text-[11px] text-zinc-500">
                    Checked automatically by Cloudflare vision safety before charging credits
                  </span>
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    onChange={(e) => handleFileSelected(e.target.files?.[0] ?? null)}
                    className="sr-only"
                  />
                </label>
              )}

              <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-zinc-800 bg-zinc-950/70 p-3 text-[11px] text-zinc-300">
                <input
                  type="checkbox"
                  checked={confirmImageRights}
                  onChange={(e) => setConfirmImageRights(e.target.checked)}
                  className="mt-0.5 rounded border-zinc-700 bg-zinc-900 text-indigo-500"
                />
                <span>
                  <strong className="inline-flex items-center gap-1 text-zinc-100">
                    <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                    Rights &amp; Safety Confirmation:
                  </strong>{" "}
                  I confirm I have permission to use this image, and it will not create misleading,
                  deceptive, or non-consensual content of real people.
                </span>
              </label>
            </div>
          )}

          <div>
            <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
              <label htmlFor="video-prompt" className="text-xs font-medium text-zinc-300">
                Prompt Input
              </label>
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  disabled={analyzingPrompt || enhancingPrompt || prompt.trim().length < 3}
                  onClick={() => void handleAnalyzePrompt()}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-400 hover:text-indigo-300 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <Globe className="h-3 w-3" />
                  <span>{analyzingPrompt ? "Checking..." : "Translate & check safety"}</span>
                </button>
                <button
                  type="button"
                  disabled={enhancingPrompt || analyzingPrompt || prompt.trim().length < 3}
                  onClick={() => void handleEnhancePrompt()}
                  className="inline-flex items-center gap-1 rounded-md border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-[11px] font-medium text-indigo-300 hover:bg-indigo-500/20 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <Wand2 className="h-3 w-3" />
                  <span>{enhancingPrompt ? "Enhancing..." : "Enhance motion prompt (Optional)"}</span>
                </button>
              </div>
            </div>
            <textarea
              id="video-prompt"
              rows={4}
              value={prompt}
              maxLength={1500}
              onChange={(e) => {
                setPrompt(e.target.value);
                setAnalysis(null);
                setEnhanceResult(null);
                setEnhancedPreviewText("");
                setUseEnhancedPrompt(false);
                setIdempotencyKey(generateIdempotencyKey());
              }}
              placeholder="Describe your scene, actions, and camera movement (English, Hindi, Hinglish supported)..."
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
              <p className="text-[11px] text-zinc-400">
                Normalized English sent:{" "}
                <span className="text-zinc-200">{analysis.normalized_prompt}</span>
              </p>
            </div>
          )}

          {enhanceResult && (
            <div className="space-y-2.5 rounded-xl border border-indigo-500/30 bg-indigo-500/5 p-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-medium text-indigo-200">
                  <Wand2 className="h-3.5 w-3.5 text-indigo-400" />
                  <span>Enhanced Prompt Preview (Review before generating)</span>
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setEnhanceResult(null);
                    setEnhancedPreviewText("");
                    setUseEnhancedPrompt(false);
                  }}
                  className="text-[11px] text-zinc-400 hover:text-zinc-200"
                >
                  Close
                </button>
              </div>
              {enhanceResult.was_translated && (
                <p className="text-[11px] text-zinc-400">
                  <strong className="text-zinc-300">Literal translation ({enhanceResult.detected_language}):</strong>{" "}
                  {enhanceResult.normalized_prompt}
                </p>
              )}
              {!enhanceResult.is_safe ? (
                <p className="text-[11px] text-rose-300">
                  Blocked by safety filter: {enhanceResult.moderation_reason || "Unsafe content"}
                </p>
              ) : (
                <>
                  <textarea
                    rows={3}
                    maxLength={1500}
                    value={enhancedPreviewText}
                    onChange={(e) => {
                      setEnhancedPreviewText(e.target.value);
                      setIdempotencyKey(generateIdempotencyKey());
                    }}
                    className="w-full rounded-lg border border-indigo-500/30 bg-zinc-950/90 px-3 py-2 text-xs text-zinc-100 focus:border-indigo-400 focus:outline-none"
                  />
                  <label className="flex cursor-pointer items-center gap-2 text-[11px] text-zinc-200">
                    <input
                      type="checkbox"
                      checked={useEnhancedPrompt}
                      onChange={(e) => {
                        setUseEnhancedPrompt(e.target.checked);
                        setIdempotencyKey(generateIdempotencyKey());
                      }}
                      className="rounded border-zinc-700 bg-zinc-900 text-indigo-500"
                    />
                    <span>Send this enhanced prompt to the video model (your original stays saved too)</span>
                  </label>
                </>
              )}
            </div>
          )}

              {engine === "wan" && (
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
              )}

              {/* Duration Buttons + Quality & Aspect Ratio */}
              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <span className="text-xs font-medium text-zinc-300">Duration</span>
                  {loadingCaps && !activeEngineCaps && (
                    <span className="text-[11px] text-indigo-300">Loading options...</span>
                  )}
                </div>
                {engine === "ltx" ? (
                  <div className="grid grid-cols-3 gap-2">
                    {(activeLtxCaps?.supported_durations ?? [2, 3, 4]).map((d) => {
                      const selected = ltxDur === d;
                      const cost = defaultLtxCost(d, ltxRes);
                      const estSec = activeLtxCaps?.gpu_seconds_by_duration?.[String(d)]?.[ltxRes];
                      return (
                        <button
                          key={d}
                          type="button"
                          onClick={() => {
                            setDurationSeconds(d);
                            setIdempotencyKey(generateIdempotencyKey());
                          }}
                          className={`rounded-xl border px-2.5 py-2 text-center text-xs font-medium transition ${
                            selected
                              ? "border-indigo-500/70 bg-indigo-500/15 text-indigo-100 shadow-xs"
                              : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700 hover:text-zinc-100"
                          }`}
                        >
                          <span className="block font-semibold">
                            {d}s{d <= 3 ? " · Fast" : ""}
                          </span>
                          <span className="block text-[10px] text-zinc-400">
                            {cost} cr{estSec ? ` · ~${estSec}s` : ""}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                ) : (
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {(activeWanCaps?.supported_durations ?? [3, 4]).map((d) => {
                      const selected = durationSeconds === d;
                      const cost = d === 3 ? 8 : d === 4 ? 10 : d === 6 ? 15 : 20;
                      return (
                        <button
                          key={d}
                          type="button"
                          onClick={() => {
                            setDurationSeconds(d);
                            setIdempotencyKey(generateIdempotencyKey());
                          }}
                          className={`rounded-xl border px-2.5 py-2 text-center text-xs font-medium transition ${
                            selected
                              ? "border-indigo-500/70 bg-indigo-500/15 text-indigo-100 shadow-xs"
                              : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700 hover:text-zinc-100"
                          }`}
                        >
                          <span className="block font-semibold">{d}s</span>
                          <span className="block text-[10px] text-zinc-400">{cost} cr</span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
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
                    {engine === "ltx" ? (
                      <>
                        <option value="512p">
                          480p / 512p ({defaultLtxCost(ltxDur, "512p")} credits · Audio)
                        </option>
                        <option value="720p">
                          720p ({defaultLtxCost(ltxDur, "720p")} credits · Audio)
                        </option>
                        {canUse1024pUpscaled && (
                          <option value="1024p_upscaled">
                            1024p (Upscaled) ({defaultLtxCost(ltxDur, "1024p_upscaled")} credits · Audio)
                          </option>
                        )}
                      </>
                    ) : (
                      (activeWanCaps?.supported_resolutions ?? ["480p"]).map((resOpt) => (
                        <option key={resOpt} value={resOpt}>
                          {resOpt} (Silent)
                        </option>
                      ))
                    )}
                  </select>
                </div>

                <div>
                  {engine === "ltx" ? (
                    <>
                      <label htmlFor="video-aspect" className="mb-1.5 block text-xs font-medium text-zinc-300">
                        Aspect Ratio
                      </label>
                      {mode === "i2v" ? (
                        <select
                          id="video-aspect"
                          value={i2vAspectRatio}
                          onChange={(e) => {
                            setI2VAspectRatio(e.target.value);
                            setIdempotencyKey(generateIdempotencyKey());
                          }}
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3 py-2 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                        >
                          <option value="auto">
                            Auto from image{detectedUploadRatio ? ` (${detectedUploadRatio})` : ""}
                          </option>
                          {(activeLtxCaps?.supported_aspect_ratios ?? [...LTX_DEFAULT_RATIOS]).map(
                            (r) => (
                              <option key={r} value={r}>
                                {r}
                              </option>
                            ),
                          )}
                        </select>
                      ) : (
                        <select
                          id="video-aspect"
                          value={aspectRatio}
                          onChange={(e) => {
                            setAspectRatio(e.target.value);
                            setIdempotencyKey(generateIdempotencyKey());
                          }}
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3 py-2 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                        >
                          {(activeLtxCaps?.supported_aspect_ratios ?? [...LTX_DEFAULT_RATIOS]).map(
                            (r) => (
                              <option key={r} value={r}>
                                {r}
                              </option>
                            ),
                          )}
                        </select>
                      )}
                    </>
                  ) : mode === "i2v" ? (
                    <>
                      <span className="mb-1.5 block text-xs font-medium text-zinc-300">
                        Aspect Ratio
                      </span>
                      <div className="rounded-xl border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-xs text-zinc-400">
                        Auto from image (16:9, 9:16, 1:1)
                      </div>
                    </>
                  ) : (
                    <>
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
                        {(capabilities?.supported_aspect_ratios ?? [...WAN_DEFAULT_RATIOS]).map(
                          (r) => (
                            <option key={r} value={r}>
                              {r}
                            </option>
                          ),
                        )}
                      </select>
                    </>
                  )}
                </div>
              </div>

              {/* Steps & Prompt Guidance Settings (Wan 2.2 only) */}
              {engine === "wan" && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="video-steps" className="mb-1.5 block text-xs font-medium text-zinc-300">
                      Inference Steps
                    </label>
                    <select
                      id="video-steps"
                      value={steps}
                      onChange={(e) => {
                        setSteps(Number(e.target.value));
                        setIdempotencyKey(generateIdempotencyKey());
                      }}
                      className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3 py-2 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                    >
                      <option value={4}>4 steps (Lightning Default · Fastest)</option>
                      <option value={6}>6 steps (+50% ZeroGPU time)</option>
                      {(activeWanCaps?.max_steps ?? 8) >= 8 && (
                        <option value={8}>8 steps (Max Detail · 2x ZeroGPU time)</option>
                      )}
                    </select>
                  </div>

                  <div>
                    <label htmlFor="video-guidance" className="mb-1.5 block text-xs font-medium text-zinc-300">
                      Prompt Guidance (CFG)
                    </label>
                    <select
                      id="video-guidance"
                      value={guidancePreset}
                      onChange={(e) => {
                        setGuidancePreset(e.target.value as "balanced" | "medium" | "strong");
                        setIdempotencyKey(generateIdempotencyKey());
                      }}
                      className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3 py-2 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                    >
                      <option value="balanced">
                        Balanced (CFG 1.0 / 1.0 · Fast GPU · Recommended)
                      </option>
                      <option value="medium">
                        Extra Guidance (CFG 1.0 / 2.0 · 2.2x GPU time)
                      </option>
                      <option value="strong">
                        Strict Prompt Follow (CFG 1.5 / 3.5 · 2.2x GPU time)
                      </option>
                    </select>
                  </div>
                </div>
              )}

              <p className="flex items-start gap-2 rounded-xl border border-zinc-800/80 bg-zinc-950/50 p-3 text-[11px] text-zinc-400">
                <SlidersHorizontal className="mt-0.5 h-3.5 w-3.5 shrink-0 text-indigo-400" />
                <span>
                  {engine === "ltx" ? (
                    <>
                      <strong>LTX-2.3</strong> outputs{" "}
                      <strong>
                        {ltxDur}s MP4 with synchronized audio
                        {effectiveLtxRatio && LTX_PIXEL_MAP[ltxRes]?.[effectiveLtxRatio]
                          ? ` (${LTX_PIXEL_MAP[ltxRes][effectiveLtxRatio]})`
                          : ""}
                      </strong>
                      {ltxDurationGpus?.[ltxRes]
                        ? ` (~${ltxDurationGpus[ltxRes]}s ZeroGPU)`
                        : ""}
                      .{" "}
                      {canUse1024pUpscaled
                        ? resolution === "1024p_upscaled"
                          ? "1024p (Upscaled) is capped at 1536×1024 for ZeroGPU safety."
                          : "1024p (Upscaled) is available for this aspect ratio in the Quality menu."
                        : "1024p (Upscaled) is hidden for this aspect ratio and unlocks on 1:1, 3:2, and 2:3."}{" "}
                      {ltxDurationCosts
                        ? "Use 2s/3s @ 512p to get ~10–13 videos/day on a free HF token."
                        : null}
                    </>
                  ) : durationSeconds === 6 || durationSeconds === 8 ? (
                    <>
                      <strong>{durationSeconds}s @ 480p</strong> chains two real{" "}
                      {durationSeconds / 2}s clips (Clip 1 → exact last frame → Clip 2 →{" "}
                      <code className="font-mono">ffmpeg</code> join; ~
                      {mode === "i2v" ? "120s" : "100s"} ZeroGPU; a subtle transition may appear at
                      the {durationSeconds / 2}s mark).
                    </>
                  ) : (
                    <>
                      Wan 2.2 supports <strong>3s &amp; 4s @ 480p</strong> (~31–39s ZeroGPU @ CFG 1.0){" "}
                      {mode === "i2v" ? (
                        <>matching your uploaded image&apos;s aspect ratio.</>
                      ) : (
                        <>
                          in <strong>16:9, 9:16, 1:1, 4:3, 3:4</strong>. Switch to{" "}
                          <strong>LTX-2.3</strong> above for 2s–4s audio &amp; 720p.
                        </>
                      )}{" "}
                      {activeWanCaps && !activeWanCaps.supported_durations.includes(6) ? (
                        <span className="text-amber-300">
                          6s &amp; 8s chaining is waiting for <code className="font-mono">imageio-ffmpeg</code>{" "}
                          (run <code className="font-mono">pip install -r requirements.txt</code> and restart
                          backend).
                        </span>
                      ) : null}
                    </>
                  )}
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
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-xs font-medium text-zinc-200">Credit Cost Preview</p>
                    {usingPersonalToken ? (
                      <p className="text-[11px] text-emerald-300">
                        Personal HF token active (app GPU budget bypassed) ·{" "}
                        <Link to="/app/settings" className="underline hover:text-emerald-200">
                          Manage in Settings
                        </Link>
                      </p>
                    ) : (
                      <p className="text-[11px] text-zinc-500">
                        Daily videos:{" "}
                        {activeQuote
                          ? `${activeQuote.daily_used} / ${activeQuote.daily_limit}`
                          : activeCaps
                            ? `${activeCaps.daily_video_used} / ${activeCaps.daily_video_limit}`
                            : "—"}
                        {" · "}ZeroGPU:{" "}
                        {activeQuote?.hf_gpu_seconds_limit != null
                          ? `${activeQuote.hf_gpu_seconds_used ?? 0}s / ${activeQuote.hf_gpu_seconds_limit}s`
                          : i2vCapabilities
                            ? `${i2vCapabilities.hf_gpu_seconds_used}s / ${i2vCapabilities.hf_gpu_seconds_limit}s`
                            : "—"}{" "}
                        ·{" "}
                        <Link to="/app/settings" className="text-indigo-400 hover:text-indigo-300">
                          Use your own HF token →
                        </Link>
                      </p>
                    )}
                  </div>
                  <div className="text-right">
                    <span className="font-mono text-sm font-semibold text-zinc-100">
                      {`${activeQuote?.credit_cost ?? fallbackCost} credits`}
                    </span>
                    <p className="text-[11px] text-zinc-500">
                      {activeQuote ? (
                        <>
                          After: <span className="font-mono">{activeQuote.balance_after}</span>
                        </>
                      ) : videoWallet ? (
                        <>
                          Est. after:{" "}
                          <span className="font-mono">
                            {Math.max(0, videoWallet.balance - fallbackCost)}
                          </span>
                        </>
                      ) : (
                        "Syncing quote..."
                      )}
                    </p>
                  </div>
                </div>
                {activeQuote?.reason && (
                  <p className="mt-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs font-medium text-rose-300">
                    {activeQuote.reason}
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
                    ? mode === "i2v"
                      ? "Safety check & reserving..."
                      : "Reserving credits..."
                    : isJobInFlight
                      ? activeJob?.status_label || "Processing..."
                      : mode === "i2v"
                        ? `Animate Image (${activeQuote?.credit_cost ?? fallbackCost} credits)`
                        : `Generate Video (${activeQuote?.credit_cost ?? fallbackCost} credits)`}
                </span>
              </button>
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
                {activeJob && (
                  <button
                    type="button"
                    onClick={() => setActiveJob(null)}
                    className="inline-flex items-center gap-1 rounded-full border border-zinc-800 bg-zinc-900 px-2.5 py-1 text-[11px] font-medium text-zinc-400 hover:text-zinc-200"
                  >
                    <span>Clear</span>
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
              <div className="mt-4 space-y-2 border-t border-zinc-800/80 pt-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2 text-zinc-400">
                    <span className="text-zinc-400">
                      Language:{" "}
                      <strong className="text-zinc-200">
                        {activeJob.detected_language || "—"}
                      </strong>
                      {Boolean(activeJob.settings_json?.used_prompt_enhancer) && (
                        <span className="ml-2 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-[10px] font-medium text-indigo-300">
                          Enhanced Prompt Sent
                        </span>
                      )}
                      {Boolean(activeJob.settings_json?.supports_audio) && (
                        <span className="ml-2 inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                          <Volume2 className="h-2.5 w-2.5" />
                          <span>With Audio</span>
                        </span>
                      )}
                      {Boolean(activeJob.settings_json?.used_personal_hf_token) && (
                        <span className="ml-2 inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                          <KeyRound className="h-2.5 w-2.5" />
                          <span>Personal HF Token</span>
                        </span>
                      )}
                    </span>
                  <span className="font-mono">
                    {activeJob.duration_ms != null
                      ? `Completed in ${(activeJob.duration_ms / 1000).toFixed(1)}s`
                      : "Job persists across browser refresh"}
                  </span>
                </div>
                <div className="space-y-1 rounded-lg border border-zinc-800/80 bg-zinc-950/70 p-2.5 text-[11px]">
                  <p className="text-zinc-400">
                    <strong className="text-zinc-200">Original prompt:</strong>{" "}
                    <span className="text-zinc-300">{activeJob.original_prompt}</span>
                  </p>
                  <p className="text-zinc-400">
                    <strong className="text-zinc-200">Normalized prompt sent to model:</strong>{" "}
                    <span className="text-indigo-200">
                      {activeJob.normalized_prompt || activeJob.original_prompt}
                    </span>
                  </p>
                  {typeof activeJob.settings_json?.literal_normalized_prompt === "string" &&
                    activeJob.settings_json.literal_normalized_prompt !==
                      (activeJob.normalized_prompt || activeJob.original_prompt) && (
                      <p className="text-zinc-500">
                        <strong>Literal translation:</strong>{" "}
                        {activeJob.settings_json.literal_normalized_prompt}
                      </p>
                    )}
                  <p className="font-mono text-[10px] text-zinc-500">
                    Settings sent:{" "}
                    {activeJob.settings_json?.engine === "ltx"
                      ? `LTX-2.3 (Audio) · ${String(activeJob.settings_json?.duration_seconds ?? 4)}s · ${
                          activeJob.settings_json?.resolution === "1024p_upscaled"
                            ? "1024p (Upscaled)"
                            : String(activeJob.settings_json?.resolution ?? "720p")
                        } · ${String(activeJob.settings_json?.aspect_ratio ?? "16:9")}`
                      : `Wan 2.2 · ${String(activeJob.settings_json?.duration_seconds ?? 4)}s · ${String(activeJob.settings_json?.resolution ?? "480p")} · ${String(activeJob.settings_json?.aspect_ratio ?? "16:9")} · ${String(activeJob.settings_json?.steps ?? 4)} steps · CFG ${String(activeJob.settings_json?.guidance_scale ?? 1.0)} / ${String(activeJob.settings_json?.guidance_scale_2 ?? 1.0)}`}
                  </p>
                </div>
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
                    {activeJob.settings_json?.supports_audio ? "With Audio · " : ""}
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
                badge={
                  activeJob
                    ? activeJob.status_label
                    : mode === "i2v"
                      ? "Ready for Image-to-Video"
                      : "Ready for Text-to-Video"
                }
                title="No video generated yet"
                description={
                  mode === "i2v"
                    ? "Upload a starting image and motion prompt to generate a 2s–4s LTX (Audio) or 3s–8s Wan 2.2 MP4 saved automatically to private Supabase Storage."
                    : "Submit a prompt to generate a 2s–4s LTX (Audio) or 3s–8s Wan 2.2 MP4 clip saved automatically to private Supabase Storage."
                }
              />
            )}
          </SurfaceCard>
        </div>
      </div>
    </div>
  );
}
