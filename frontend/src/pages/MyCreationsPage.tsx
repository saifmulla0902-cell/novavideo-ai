import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import {
  AlertCircle,
  Download,
  Eye,
  Film,
  Flag,
  FolderPlus,
  HardDrive,
  Image,
  Play,
  RefreshCw,
  Trash2,
  X,
} from "lucide-react";
import { AddToProjectModal } from "../components/AddToProjectModal";
import { EmptyStateCard, PageHeader, SurfaceCard } from "../components/ui";
import { useAuth } from "../context/AuthContext";
import {
  deleteMediaItem,
  fetchMediaDownloadUrl,
  fetchMediaList,
  reportMediaItem,
  type MediaAssetOut,
} from "../lib/api";
import { formatBytes, formatTimestamp } from "../lib/format";

export function MyCreationsPage() {
  const { session, refreshUserState } = useAuth();
  const accessToken = session?.access_token;

  const [items, setItems] = useState<MediaAssetOut[]>([]);
  const [total, setTotal] = useState(0);
  const [storageUsed, setStorageUsed] = useState(0);
  const [storageCap, setStorageCap] = useState(52_428_800);
  const [mediaFilter, setMediaFilter] = useState<"all" | "image" | "video">("all");

  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [previewItem, setPreviewItem] = useState<MediaAssetOut | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [reportingItem, setReportingItem] = useState<MediaAssetOut | null>(null);
  const [reportReason, setReportReason] = useState("");
  const [projectModalItem, setProjectModalItem] = useState<MediaAssetOut | null>(null);
  const [projectToast, setProjectToast] = useState<{ title: string; projectId: string } | null>(null);

  const loadMedia = useCallback(async () => {
    if (!accessToken) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetchMediaList(accessToken, { media_type: mediaFilter, limit: 30 });
      setItems(res.items);
      setTotal(res.total);
      setStorageUsed(res.storage_used_bytes);
      setStorageCap(res.storage_cap_bytes);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load saved creations.");
    } finally {
      setLoading(false);
    }
  }, [accessToken, mediaFilter]);

  useEffect(() => {
    void loadMedia();
  }, [loadMedia]);

  const handleDownload = async (item: MediaAssetOut) => {
    if (!accessToken) return;
    setBusyId(item.id);
    setErrorMsg(null);
    try {
      const dl = await fetchMediaDownloadUrl(accessToken, item.id);
      const anchor = document.createElement("a");
      anchor.href = dl.download_url;
      anchor.download = dl.filename;
      anchor.rel = "noopener noreferrer";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not generate download link.");
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (item: MediaAssetOut) => {
    if (!accessToken) return;
    if (!window.confirm("Delete this media permanently from private cloud storage?")) return;
    setBusyId(item.id);
    setErrorMsg(null);
    try {
      const res = await deleteMediaItem(accessToken, item.id);
      setItems((prev) => prev.filter((x) => x.id !== item.id));
      setTotal((t) => Math.max(0, t - 1));
      setStorageUsed(res.storage_used_bytes);
      if (previewItem?.id === item.id) setPreviewItem(null);
      await refreshUserState();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to delete media.");
    } finally {
      setBusyId(null);
    }
  };

  const handleReportSubmit = async () => {
    if (!accessToken || !reportingItem || reportReason.trim().length < 3) return;
    setBusyId(reportingItem.id);
    setErrorMsg(null);
    try {
      const updated = await reportMediaItem(accessToken, reportingItem.id, reportReason.trim());
      setItems((prev) => prev.map((x) => (x.id === updated.id ? updated : x)));
      setReportingItem(null);
      setReportReason("");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit report.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Library"
        title="My Creations"
        description="Browse saved private cloud images and videos with signed previews, prompts, dimensions, and signed downloads."
        actions={
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadMedia()}
            className="inline-flex items-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-3.5 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
        }
      />

      {/* Filter & Storage Summary */}
      <SurfaceCard className="p-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap gap-2">
            {(
              [
                { id: "all", label: `All (${total})` },
                { id: "image", label: "Images" },
                { id: "video", label: "Videos" },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setMediaFilter(tab.id)}
                className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                  mediaFilter === tab.id
                    ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-200"
                    : "border-zinc-800 bg-zinc-950/70 text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2 text-xs text-zinc-400">
            <HardDrive className="h-4 w-4 text-indigo-400" />
            <span>Private storage:</span>
            <span className="font-mono text-zinc-200">
              {formatBytes(storageUsed)} / {formatBytes(storageCap)}
            </span>
          </div>
        </div>
      </SurfaceCard>

      {errorMsg && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <span>{errorMsg}</span>
        </div>
      )}

      {items.length > 0 ? (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((item) => {
            const lang =
              typeof item.settings_snapshot?.detected_language === "string"
                ? item.settings_snapshot.detected_language
                : null;
            const qualityLabel =
              typeof item.settings_snapshot?.quality === "string"
                ? item.settings_snapshot.quality
                : "standard";

            return (
              <SurfaceCard key={item.id} className="flex flex-col overflow-hidden">
                <button
                  type="button"
                  onClick={() => setPreviewItem(item)}
                  className="group relative aspect-square w-full overflow-hidden bg-zinc-950 text-left"
                >
                  {item.preview_url ? (
                    item.media_type === "video" ? (
                      <>
                        <video
                          src={item.preview_url}
                          muted
                          playsInline
                          preload="metadata"
                          className="h-full w-full object-cover"
                        />
                        <span className="absolute inset-0 flex items-center justify-center bg-black/25 transition group-hover:bg-black/15">
                          <span className="flex h-10 w-10 items-center justify-center rounded-full border border-white/25 bg-zinc-950/80 text-white">
                            <Play className="ml-0.5 h-4 w-4" />
                          </span>
                        </span>
                      </>
                    ) : (
                      <img
                        src={item.preview_url}
                        alt={item.prompt_snapshot}
                        className="h-full w-full object-cover transition duration-300 group-hover:scale-[1.02]"
                      />
                    )
                  ) : (
                    <div className="flex h-full flex-col items-center justify-center p-4 text-center text-xs text-zinc-500">
                      <Image className="mb-2 h-6 w-6 text-zinc-600" />
                      <span>{item.preview_error || "Signed preview unavailable"}</span>
                    </div>
                  )}
                  <span className="absolute top-3 left-3 rounded-md border border-zinc-700/80 bg-zinc-950/85 px-2 py-0.5 text-[10px] font-medium uppercase text-zinc-200 backdrop-blur-xs">
                    {item.media_type}
                    {item.duration_seconds ? ` · ${item.duration_seconds}s` : ""}
                  </span>
                  {item.is_reported && (
                    <span className="absolute top-3 right-3 rounded-md border border-amber-500/40 bg-amber-950/90 px-2 py-0.5 text-[10px] font-medium text-amber-300">
                      Reported
                    </span>
                  )}
                </button>

                <div className="flex flex-1 flex-col justify-between space-y-4 p-4">
                  <div className="space-y-2">
                    <p className="line-clamp-2 text-xs font-medium text-zinc-100">
                      {item.prompt_snapshot}
                    </p>
                    <div className="flex flex-wrap gap-1.5 text-[11px] text-zinc-400">
                      <span>{item.width && item.height ? `${item.width}×${item.height}` : "—"}</span>
                      <span>·</span>
                      <span>{item.aspect_ratio || "1:1"}</span>
                      <span>·</span>
                      <span>{qualityLabel}</span>
                      {lang && (
                        <>
                          <span>·</span>
                          <span>{lang}</span>
                        </>
                      )}
                    </div>
                    <p className="text-[11px] text-zinc-500">
                      {formatTimestamp(item.created_at)} · {formatBytes(item.file_size_bytes)}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 border-t border-zinc-800/80 pt-3">
                    <button
                      type="button"
                      onClick={() => setPreviewItem(item)}
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800/90 px-2.5 py-1.5 text-[11px] font-medium text-zinc-100 transition hover:bg-zinc-700"
                    >
                      <Eye className="h-3.5 w-3.5" />
                      <span>Preview</span>
                    </button>
                    <button
                      type="button"
                      disabled={busyId === item.id}
                      onClick={() => void handleDownload(item)}
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800/90 px-2.5 py-1.5 text-[11px] font-medium text-zinc-100 transition hover:bg-zinc-700 disabled:opacity-50"
                    >
                      <Download className="h-3.5 w-3.5" />
                      <span>Download</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setProjectToast(null);
                        setProjectModalItem(item);
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/30 bg-indigo-500/10 px-2.5 py-1.5 text-[11px] font-medium text-indigo-300 transition hover:bg-indigo-500/20"
                    >
                      <FolderPlus className="h-3.5 w-3.5" />
                      <span>Add to project</span>
                    </button>
                    <button
                      type="button"
                      disabled={busyId === item.id}
                      onClick={() => {
                        setReportingItem(item);
                        setReportReason("");
                      }}
                      title="Report content issue"
                      className="inline-flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-900 px-2 py-1.5 text-[11px] text-zinc-400 transition hover:border-amber-500/40 hover:text-amber-300"
                    >
                      <Flag className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      disabled={busyId === item.id}
                      onClick={() => void handleDelete(item)}
                      title="Delete permanently"
                      className="ml-auto inline-flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-[11px] text-rose-400 transition hover:border-rose-500/40 hover:bg-rose-500/10 disabled:opacity-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      <span>Delete</span>
                    </button>
                  </div>
                </div>
              </SurfaceCard>
            );
          })}
        </div>
      ) : (
        <SurfaceCard className="p-6">
          <EmptyStateCard
            icon={Film}
            badge="Private Supabase Storage"
            title="No creations saved yet"
            description="Generated images save automatically to private cloud storage and appear here across logouts and devices."
            action={
              <Link
                to="/app/image-studio"
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-500 to-violet-600 px-4 py-2 text-xs font-medium text-white transition hover:from-indigo-400 hover:to-violet-500"
              >
                <Image className="h-3.5 w-3.5" />
                <span>Create in Image Studio</span>
              </Link>
            }
          />
        </SurfaceCard>
      )}

      {/* Preview Modal */}
      {previewItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-xs">
          <div className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl">
            <div className="flex shrink-0 items-center justify-between border-b border-zinc-800 px-5 py-3.5">
              <h3 className="text-sm font-semibold text-zinc-100">Creation Preview</h3>
              <button
                type="button"
                onClick={() => setPreviewItem(null)}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                aria-label="Close preview"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-auto bg-black/60 p-4 text-center">
              {previewItem.preview_url ? (
                previewItem.media_type === "video" ? (
                  <video
                    src={previewItem.preview_url}
                    controls
                    autoPlay
                    playsInline
                    className="mx-auto max-h-[55vh] w-full rounded-lg"
                  />
                ) : (
                  <img
                    src={previewItem.preview_url}
                    alt={previewItem.prompt_snapshot}
                    className="mx-auto max-h-[55vh] rounded-lg object-contain"
                  />
                )
              ) : (
                <p className="py-12 text-xs text-zinc-400">Preview unavailable</p>
              )}
            </div>
            <div className="shrink-0 space-y-3 border-t border-zinc-800 p-5 text-xs">
              <p className="text-zinc-200">{previewItem.prompt_snapshot}</p>
              {typeof previewItem.settings_snapshot?.normalized_prompt === "string" &&
                previewItem.settings_snapshot.normalized_prompt !== previewItem.prompt_snapshot && (
                  <p className="text-[11px] text-zinc-400">
                    Normalized prompt:{" "}
                    <span className="text-zinc-300">
                      {previewItem.settings_snapshot.normalized_prompt}
                    </span>
                  </p>
                )}
              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <span className="text-zinc-500">
                  {previewItem.width}×{previewItem.height} · {previewItem.aspect_ratio} ·{" "}
                  {formatBytes(previewItem.file_size_bytes)} ·{" "}
                  {formatTimestamp(previewItem.created_at)}
                </span>
                <button
                  type="button"
                  onClick={() => void handleDownload(previewItem)}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-500 px-4 py-2 font-medium text-white hover:bg-indigo-400"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>Download</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Report Modal */}
      {reportingItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md space-y-4 rounded-2xl border border-zinc-800 bg-zinc-950 p-5">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-zinc-100">Report Generated Media</h3>
              <button
                type="button"
                onClick={() => setReportingItem(null)}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <textarea
              rows={3}
              value={reportReason}
              onChange={(e) => setReportReason(e.target.value)}
              placeholder="Describe the safety or quality issue..."
              className="w-full rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:outline-none"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setReportingItem(null)}
                className="rounded-xl border border-zinc-800 px-3.5 py-2 text-xs text-zinc-300"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={reportReason.trim().length < 3 || busyId === reportingItem.id}
                onClick={() => void handleReportSubmit()}
                className="rounded-xl bg-amber-500 px-4 py-2 text-xs font-medium text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
              >
                Submit Report
              </button>
            </div>
          </div>
        </div>
      )}

      {projectToast && (
        <div className="fixed bottom-4 right-4 z-40 flex items-center gap-3 rounded-2xl border border-emerald-500/40 bg-zinc-950 px-4 py-3 text-xs text-emerald-200 shadow-2xl">
          <span>
            Added clip to <strong className="text-zinc-100">{projectToast.title}</strong>.
          </span>
          <Link
            to={`/app/projects?project=${projectToast.projectId}`}
            className="font-medium text-indigo-400 underline hover:text-indigo-300"
          >
            Open Project
          </Link>
          <button
            type="button"
            onClick={() => setProjectToast(null)}
            className="rounded-md p-1 text-zinc-400 hover:bg-zinc-800"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      <AddToProjectModal
        accessToken={accessToken}
        mediaItem={projectModalItem}
        onClose={() => setProjectModalItem(null)}
        onAdded={(title, projectId) => {
          setProjectToast({ title, projectId });
        }}
      />
    </div>
  );
}
