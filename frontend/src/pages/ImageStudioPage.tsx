import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Coins,
  Download,
  FolderKanban,
  Globe,
  Image,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Upload,
  X,
} from "lucide-react";
import { EmptyStateCard, PageHeader, SurfaceCard } from "../components/ui";
import { GenerationProgressPanel } from "../components/GenerationProgressPanel";
import { useAuth } from "../context/AuthContext";
import {
  analyzePromptText,
  createImageEditGeneration,
  createImageGeneration,
  fetchGenerationsHistory,
  fetchGenerationQuote,
  fetchGenerationStatus,
  fetchImageCapabilities,
  fetchImageEditCapabilities,
  fetchMediaDownloadUrl,
  type GenerationJobOut,
  type ImageCapabilitiesResponse,
  type ImageEditCapabilitiesResponse,
  type PromptAnalysisResponse,
  type QuoteResponse,
} from "../lib/api";
import { fetchProjects, type ProjectOut } from "../lib/projectsApi";
import { formatBytes } from "../lib/format";

type ImageMode = "t2i" | "i2i";
type ImageQuality = "standard" | "high_quality";

const ASPECT_RATIO_LABELS: Record<string, string> = {
  "1:1": "1:1 Square (1024×1024)",
  "16:9": "16:9 Widescreen (1280×720)",
  "9:16": "9:16 Portrait (720×1280)",
  "4:3": "4:3 Standard (1024×768)",
  "3:4": "3:4 Vertical (768×1024)",
  "3:2": "3:2 Photo (1152×768)",
  "2:3": "2:3 Portrait Photo (768×1152)",
};

const IN_FLIGHT_STATUSES = new Set([
  "preparing_prompt",
  "waiting_in_queue",
  "generating",
  "saving",
]);

function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `img-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function ImageStudioPage() {
  const { session, userState, refreshUserState } = useAuth();
  const [mode, setMode] = useState<ImageMode>("t2i");
  const [prompt, setPrompt] = useState("");
  const [quality, setQuality] = useState<ImageQuality>("standard");
  const [aspectRatio, setAspectRatio] = useState("1:1");
  const [idempotencyKey, setIdempotencyKey] = useState(() => generateIdempotencyKey());

  const [capabilities, setCapabilities] = useState<ImageCapabilitiesResponse | null>(null);
  const [editCapabilities, setEditCapabilities] = useState<ImageEditCapabilitiesResponse | null>(null);
  const [editAspectRatio, setEditAspectRatio] = useState("1:1");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadPreviewUrl, setUploadPreviewUrl] = useState<string | null>(null);
  const [confirmImageRights, setConfirmImageRights] = useState(false);

  const [quote, setQuote] = useState<QuoteResponse | null>(null);
  const [analysis, setAnalysis] = useState<PromptAnalysisResponse | null>(null);
  const [analyzingPrompt, setAnalyzingPrompt] = useState(false);

  const [activeJob, setActiveJob] = useState<GenerationJobOut | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [projects, setProjects] = useState<ProjectOut[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");

  const accessToken = session?.access_token;

  useEffect(() => {
    return () => {
      if (uploadPreviewUrl) {
        URL.revokeObjectURL(uploadPreviewUrl);
      }
    };
  }, [uploadPreviewUrl]);

  const loadCapabilitiesAndResume = useCallback(async () => {
    if (!accessToken) return;
    try {
      const [caps, editCaps, latestHistory, projectRes] = await Promise.all([
        fetchImageCapabilities(accessToken),
        fetchImageEditCapabilities(accessToken),
        fetchGenerationsHistory(accessToken, { media_type: "image", limit: 1 }),
        fetchProjects(accessToken),
      ]);
      setCapabilities(caps);
      setEditCapabilities(editCaps);
      setProjects(projectRes.items);
      setSelectedProjectId((prev) => {
        if (prev && projectRes.items.some((p) => p.id === prev)) return prev;
        return (
          projectRes.items.find((p) => p.is_default)?.id ?? projectRes.items[0]?.id ?? ""
        );
      });
      if (caps.supported_aspect_ratios.length > 0) {
        setAspectRatio((prev) =>
          caps.supported_aspect_ratios.includes(prev) ? prev : caps.supported_aspect_ratios[0],
        );
      }
      if (editCaps.supported_aspect_ratios.length > 0) {
        setEditAspectRatio((prev) =>
          editCaps.supported_aspect_ratios.includes(prev)
            ? prev
            : editCaps.supported_aspect_ratios[0],
        );
      }
      if (latestHistory.items.length > 0) {
        const latest = latestHistory.items[0];
        if (IN_FLIGHT_STATUSES.has(latest.status) || latest.media) {
          setActiveJob((prev) => prev ?? latest);
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load image capabilities.");
    }
  }, [accessToken]);

  const loadQuote = useCallback(async () => {
    if (!accessToken) return;
    try {
      const res = await fetchGenerationQuote(accessToken, {
        media_type: "image",
        quality: mode === "i2i" ? "standard_editing" : quality,
        aspect_ratio: mode === "i2i" ? editAspectRatio : aspectRatio,
      });
      setQuote(res);
    } catch {
      // Errors surfaced elsewhere when submitting
    }
  }, [accessToken, aspectRatio, editAspectRatio, mode, quality]);

  useEffect(() => {
    void loadCapabilitiesAndResume();
  }, [loadCapabilitiesAndResume]);

  useEffect(() => {
    void loadQuote();
  }, [loadQuote]);

  // Poll persisted job status cleanly until terminal state (survives browser refresh)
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
          setErrorMsg(err instanceof Error ? err.message : "Status polling failed.");
        }
      })();
    }, 1500);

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

  const handleFileSelected = (file: File | null) => {
    setErrorMsg(null);
    if (!file) {
      if (uploadPreviewUrl) URL.revokeObjectURL(uploadPreviewUrl);
      setUploadFile(null);
      setUploadPreviewUrl(null);
      return;
    }

    const allowedTypes = new Set(["image/png", "image/jpeg", "image/webp"]);
    if (!allowedTypes.has(file.type)) {
      setErrorMsg("Unsupported file type. Please upload a PNG, JPEG, or WebP image.");
      return;
    }
    const maxBytes = editCapabilities?.max_input_bytes ?? 10 * 1024 * 1024;
    if (file.size > maxBytes) {
      setErrorMsg("Uploaded image exceeds the 10 MB size limit.");
      return;
    }

    if (uploadPreviewUrl) URL.revokeObjectURL(uploadPreviewUrl);
    setUploadFile(file);
    setUploadPreviewUrl(URL.createObjectURL(file));
    setIdempotencyKey(generateIdempotencyKey());
  };

  const handleGenerate = async () => {
    if (!accessToken) return;
    if (prompt.trim().length < 3) {
      setErrorMsg("Prompt must be at least 3 characters long.");
      return;
    }

    if (mode === "i2i") {
      if (!uploadFile) {
        setErrorMsg("Please upload a source PNG, JPEG, or WebP image to edit.");
        return;
      }
      if (!confirmImageRights) {
        setErrorMsg(
          "Please confirm you have permission to use this image and will not create misleading content of real people.",
        );
        return;
      }

      setSubmitting(true);
      setErrorMsg(null);
      try {
        const created = await createImageEditGeneration(
          accessToken,
          {
            imageFile: uploadFile,
            prompt: prompt.trim(),
            aspect_ratio: editAspectRatio,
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
        setErrorMsg(err instanceof Error ? err.message : "Failed to start image editing.");
        setIdempotencyKey(generateIdempotencyKey());
      } finally {
        setSubmitting(false);
      }
      return;
    }

    setSubmitting(true);
    setErrorMsg(null);
    try {
      const created = await createImageGeneration(
        accessToken,
        {
          prompt: prompt.trim(),
          quality,
          aspect_ratio: aspectRatio,
          project_id: selectedProjectId || userState?.default_project?.id || null,
        },
        idempotencyKey,
      );
      setActiveJob(created.job);
      await refreshUserState();
      await loadQuote();
      await loadCapabilitiesAndResume();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to start image generation.");
      setIdempotencyKey(generateIdempotencyKey());
    } finally {
      setSubmitting(false);
    }
  };

  const handleDownload = async () => {
    if (!accessToken || !activeJob?.media) return;
    setDownloading(true);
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
      setErrorMsg(err instanceof Error ? err.message : "Could not generate signed download URL.");
    } finally {
      setDownloading(false);
    }
  };

  const imageWallet = userState?.wallets.image;
  const activeCaps = mode === "i2i" ? editCapabilities : capabilities;
  const providerReady = activeCaps?.is_configured ?? false;
  const disableSubmit =
    submitting ||
    isJobInFlight ||
    !providerReady ||
    prompt.trim().length < 3 ||
    (mode === "i2i" && (!uploadFile || !confirmImageRights)) ||
    (quote ? !quote.can_afford || !quote.quota_available : false);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Studio"
        title="Image Studio"
        description="Generate AI images with FLUX.1 schnell or edit uploaded photos with FLUX.2 klein on Cloudflare Workers AI with multilingual prompts, safety filtering, and private cloud saving."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900/90 px-3 py-1 text-xs text-zinc-200">
              <Coins className="h-3.5 w-3.5 text-indigo-400" />
              <span className="font-mono">{imageWallet ? imageWallet.balance : "—"}</span>
              <span className="text-zinc-400">image credits</span>
            </span>
          </div>
        }
      />

      {/* Mode Tabs */}
      <div className="inline-flex rounded-xl border border-zinc-800 bg-zinc-900/80 p-1">
        <button
          type="button"
          onClick={() => setMode("t2i")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-medium transition sm:text-sm ${
            mode === "t2i"
              ? "bg-zinc-800 text-zinc-50 shadow-xs"
              : "text-zinc-400 hover:text-zinc-100"
          }`}
        >
          <Image className="h-4 w-4 text-indigo-400" />
          <span>Text-to-Image</span>
        </button>
        <button
          type="button"
          onClick={() => {
            setMode("i2i");
            setErrorMsg(null);
            setIdempotencyKey(generateIdempotencyKey());
          }}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-medium transition sm:text-sm ${
            mode === "i2i"
              ? "bg-zinc-800 text-zinc-50 shadow-xs"
              : "text-zinc-400 hover:text-zinc-100"
          }`}
        >
          <Upload className="h-4 w-4 text-indigo-400" />
          <span>Image-to-Image Editing</span>
        </button>
      </div>

      {activeCaps && !activeCaps.is_configured && (
        <div className="flex items-start gap-3 rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4 text-xs text-amber-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div>
            <p className="font-semibold">{activeCaps.provider_message}</p>
            <p className="mt-1 text-amber-200/80">
              Add your free Cloudflare Account ID and Workers AI API Token to{" "}
              <code className="font-mono">backend/.env</code> and restart the backend server to
              generate or edit live images.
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
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-zinc-100">
              {mode === "t2i" ? "Text-to-Image Controls" : "Image-to-Image Editing"}
            </h2>
            <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
              {mode === "i2i" || aspectRatio !== "1:1"
                ? editCapabilities?.model_id || "@cf/black-forest-labs/flux-2-klein-4b"
                : capabilities?.model_id || "@cf/black-forest-labs/flux-1-schnell"}
            </span>
          </div>

          {mode === "i2i" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-zinc-300">
                  Reference Image (PNG, JPEG, WebP · max 10 MB)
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
                    alt="Uploaded reference preview"
                    className="mx-auto max-h-48 w-full rounded-lg object-contain"
                  />
                  <p className="mt-1.5 truncate text-center text-[11px] text-zinc-400">
                    {uploadFile.name} · {formatBytes(uploadFile.size)} (normalized &lt;512px before
                    FLUX.2 klein)
                  </p>
                </div>
              ) : (
                <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-zinc-700 bg-zinc-950/60 px-4 py-6 text-center transition hover:border-indigo-500/60 hover:bg-zinc-900/60">
                  <Upload className="h-5 w-5 text-indigo-400" />
                  <span className="mt-2 text-xs font-medium text-zinc-200">
                    Choose an image to edit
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
                  I confirm I have permission to use and edit this image, and it will not create
                  misleading, deceptive, or non-consensual content of real people.
                </span>
              </label>
            </div>
          )}

            <div>
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                <label htmlFor="image-prompt" className="text-xs font-medium text-zinc-300">
                  {mode === "i2i" ? "Edit Instruction Prompt" : "Prompt Input"}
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
                id="image-prompt"
                rows={4}
                value={prompt}
                maxLength={1500}
                onChange={(e) => {
                  setPrompt(e.target.value);
                  setAnalysis(null);
                  setIdempotencyKey(generateIdempotencyKey());
                }}
                placeholder={
                  mode === "i2i"
                    ? "Describe what to change (English, Hindi, Hinglish)... e.g. Change background to warm monsoon sunset with soft golden light"
                    : "Write in English, Hindi (हिन्दी), Hinglish, or other supported languages... e.g. Ek futuristic city dikhao jahan raat me neon lights ho"
                }
                className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3.5 py-2.5 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-indigo-500/60 focus:outline-none"
              />
              <div className="mt-1 flex items-center justify-between text-[11px] text-zinc-500">
                <span>Multilingual auto-detection preserves creative intent</span>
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

              {mode === "i2i" ? (
                <div>
                  <label htmlFor="edit-aspect" className="mb-1.5 block text-xs font-medium text-zinc-300">
                    Output Aspect Ratio (FLUX.2 klein · 4 fixed steps · 5 credits)
                  </label>
                  <select
                    id="edit-aspect"
                    value={editAspectRatio}
                    onChange={(e) => setEditAspectRatio(e.target.value)}
                    className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3.5 py-2.5 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                  >
                    {(
                      editCapabilities?.supported_aspect_ratios ?? [
                        "1:1",
                        "16:9",
                        "9:16",
                        "4:3",
                        "3:4",
                        "3:2",
                        "2:3",
                      ]
                    ).map((ratio) => (
                      <option key={ratio} value={ratio}>
                        {ASPECT_RATIO_LABELS[ratio] ?? ratio}
                      </option>
                    ))}
                  </select>
                </div>
              ) : (
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label htmlFor="image-aspect" className="mb-1.5 block text-xs font-medium text-zinc-300">
                      Aspect Ratio
                    </label>
                    <select
                      id="image-aspect"
                      value={aspectRatio}
                      onChange={(e) => {
                        const nextRatio = e.target.value;
                        setAspectRatio(nextRatio);
                        if (nextRatio !== "1:1" && quality !== "standard") {
                          setQuality("standard");
                        }
                        setIdempotencyKey(generateIdempotencyKey());
                      }}
                      className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3.5 py-2.5 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                    >
                      {(
                        capabilities?.supported_aspect_ratios ?? [
                          "1:1",
                          "16:9",
                          "9:16",
                          "4:3",
                          "3:4",
                          "3:2",
                          "2:3",
                        ]
                      ).map((ratio) => (
                        <option key={ratio} value={ratio}>
                          {ASPECT_RATIO_LABELS[ratio] ?? ratio}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label htmlFor="image-quality" className="mb-1.5 block text-xs font-medium text-zinc-300">
                      Quality Selection
                    </label>
                    <select
                      id="image-quality"
                      value={aspectRatio !== "1:1" ? "standard" : quality}
                      onChange={(e) => {
                        setQuality(e.target.value as ImageQuality);
                        setIdempotencyKey(generateIdempotencyKey());
                      }}
                      className="w-full rounded-xl border border-zinc-800 bg-zinc-950/80 px-3.5 py-2.5 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                    >
                      {aspectRatio !== "1:1" ? (
                        <option value="standard">Standard · 4 fixed steps (5 credits)</option>
                      ) : (
                        <>
                          <option value="standard">Standard · 4 steps (5 credits)</option>
                          <option value="high_quality">High-Quality · 8 steps (10 credits)</option>
                        </>
                      )}
                    </select>
                  </div>
                </div>
              )}

              <div className="space-y-2 rounded-xl border border-zinc-800/80 bg-zinc-950/60 p-3 text-[11px] text-zinc-400">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label
                    htmlFor="image-project-select"
                    className="inline-flex items-center gap-1.5 font-medium text-zinc-200"
                  >
                    <FolderKanban className="h-3.5 w-3.5 text-indigo-400" />
                    <span>Target Project</span>
                  </label>
                  <span>
                    {activeCaps
                      ? `${formatBytes(activeCaps.storage_used_bytes)} / ${formatBytes(activeCaps.storage_cap_bytes)} used`
                      : "—"}
                  </span>
                </div>
                <select
                  id="image-project-select"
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
                <span className="block text-zinc-500">
                  {mode === "i2i"
                    ? `FLUX.2 klein edits <512px reference images at fixed 4 steps (~${editAspectRatio === "1:1" ? 131 : 126} Neurons + safety); vision + text safety checks run before charging.`
                    : aspectRatio !== "1:1"
                      ? `FLUX.2 klein generates ${ASPECT_RATIO_LABELS[aspectRatio] ?? aspectRatio} at fixed 4 steps (~105 Neurons + safety). Switch to 1:1 to use FLUX.1 schnell (8-step High-Quality option).`
                      : `FLUX.1 schnell generates 1:1 square images (~${quality === "high_quality" ? 96 : 58} Neurons + safety) and does not accept negative prompts.`}
                </span>
              </div>

              {/* Quote Box */}
              <div className="rounded-xl border border-zinc-800 bg-zinc-950/80 px-4 py-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-xs font-medium text-zinc-200">Credit Cost Preview</p>
                    <p className="text-[11px] text-zinc-500">
                      App daily image usage:{" "}
                      {quote ? `${quote.daily_used} / ${quote.daily_limit}` : "—"}
                      {quote?.cf_neurons_limit
                        ? ` · CF Neurons: ${quote.cf_neurons_used ?? 0} / ${quote.cf_neurons_limit}`
                        : ""}
                    </p>
                  </div>
                  <div className="text-right">
                    <span className="font-mono text-sm font-semibold text-zinc-100">
                      {quote ? `${quote.credit_cost} credits` : mode === "i2i" ? "5 credits" : "—"}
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
                    ? "Running safety & reserving credits..."
                    : isJobInFlight
                      ? activeJob?.status_label || "Processing..."
                      : mode === "i2i"
                        ? "Apply AI Edit (5 credits)"
                        : "Generate Image"}
                </span>
              </button>
        </SurfaceCard>

        {/* Preview & Real Job Status Column */}
        <SurfaceCard className="space-y-4 p-6 lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-zinc-100">Image Preview</h2>
              <p className="text-xs text-zinc-500">
                Real database job status &amp; private signed URL playback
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
                <span>{downloading ? "Signing..." : "Download Image"}</span>
              </button>
            ) : (
              <button
                type="button"
                disabled
                title="Generate an image first to enable download"
                className="inline-flex cursor-not-allowed items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-900/70 px-4 py-2 text-xs font-medium text-zinc-500 opacity-70"
              >
                <Download className="h-3.5 w-3.5" />
                <span>Download</span>
              </button>
            )}
          </div>

          {activeJob && (
            <div className="rounded-xl border border-zinc-800 bg-zinc-950/75 p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  {activeJob.status === "completed" ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                  ) : activeJob.status === "failed" ? (
                    <AlertCircle className="h-4 w-4 text-rose-400" />
                  ) : (
                    <Activity className="h-4 w-4 animate-pulse text-indigo-400" />
                  )}
                  <span className="font-semibold text-zinc-100">{activeJob.status_label}</span>
                  {activeJob.detected_language && (
                    <span className="rounded-md border border-zinc-800 bg-zinc-900 px-2 py-0.5 text-[11px] text-zinc-300">
                      Lang: {activeJob.detected_language}
                    </span>
                  )}
                </div>

                <span className="font-mono text-[11px] text-zinc-400">
                  {activeJob.duration_ms != null
                    ? `${(activeJob.duration_ms / 1000).toFixed(2)}s`
                    : "In progress"}
                </span>
              </div>

              {activeJob.normalized_prompt &&
                activeJob.normalized_prompt !== activeJob.original_prompt && (
                  <p className="mt-2 text-[11px] text-zinc-400">
                    Normalized prompt:{" "}
                    <span className="text-zinc-200">{activeJob.normalized_prompt}</span>
                  </p>
                )}

              {activeJob.status === "failed" && (
                <p className="mt-2 text-rose-300">
                  {activeJob.error_message || "Generation failed."}{" "}
                  {activeJob.refunded ? `(${activeJob.credit_cost} credits refunded)` : ""}
                </p>
              )}
            </div>
          )}

          {activeJob?.media?.preview_url ? (
            <div className="space-y-3">
              <div className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950">
                <img
                  src={activeJob.media.preview_url}
                  alt={activeJob.original_prompt}
                  className="mx-auto max-h-[540px] w-full object-contain"
                />
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-zinc-400">
                <span>
                  {activeJob.media.width}×{activeJob.media.height} ·{" "}
                  {activeJob.media.aspect_ratio} · {formatBytes(activeJob.media.file_size_bytes)}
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
            <GenerationProgressPanel job={activeJob} kind="image" />
          ) : (
            <EmptyStateCard
              icon={Image}
              badge={activeJob ? activeJob.status_label : "Ready for Text-to-Image"}
              title="No generated image preview yet"
              description="Submit a prompt in English, Hindi, or Hinglish to generate an image and save it automatically to private Supabase Storage."
            />
          )}
        </SurfaceCard>
      </div>
    </div>
  );
}
