import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  Check,
  Edit3,
  Film,
  FolderKanban,
  FolderPlus,
  Image,
  Layers,
  Play,
  Plus,
  RefreshCw,
  Scissors,
  SkipBack,
  SkipForward,
  Square,
  Trash2,
  Video,
  X,
} from "lucide-react";
import {
  DisabledActionButton,
  EmptyStateCard,
  PageHeader,
  SurfaceCard,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { fetchMediaList, type MediaAssetOut } from "../lib/api";
import { formatBytes, formatTimestamp } from "../lib/format";
import {
  addProjectClip,
  createProject,
  deleteProject,
  fetchProjectDetail,
  fetchProjects,
  removeProjectClip,
  reorderProjectClips,
  updateProject,
  type ProjectDetailOut,
  type ProjectOut,
} from "../lib/projectsApi";

export function MyProjectsPage() {
  const { session } = useAuth();
  const accessToken = session?.access_token;
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedProjectId = searchParams.get("project");

  const [projects, setProjects] = useState<ProjectOut[]>([]);
  const [selectedDetail, setSelectedDetail] = useState<ProjectDetailOut | null>(null);
  const [loadingList, setLoadingList] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [busyAction, setBusyAction] = useState(false);

  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);

  // Create project panel
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newDescription, setNewDescription] = useState("");

  // Rename inline form
  const [renaming, setRenaming] = useState(false);
  const [renameTitle, setRenameTitle] = useState("");
  const [renameDescription, setRenameDescription] = useState("");

  // Delete confirmation bar
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);

  // Add existing media modal
  const [addMediaOpen, setAddMediaOpen] = useState(false);
  const [libraryFilter, setLibraryFilter] = useState<"all" | "image" | "video">("all");
  const [libraryItems, setLibraryItems] = useState<MediaAssetOut[]>([]);
  const [loadingLibrary, setLoadingLibrary] = useState(false);
  const [addingAssetId, setAddingAssetId] = useState<string | null>(null);

  // Sequential storyboard preview state
  const [activeClipIndex, setActiveClipIndex] = useState(0);
  const [isPlayingSequence, setIsPlayingSequence] = useState(false);
  const previewVideoRef = useRef<HTMLVideoElement | null>(null);

  const applyDetailState = (detail: ProjectDetailOut) => {
    setSelectedDetail(detail);
    setProjects((prev) =>
      prev.map((item) => (item.id === detail.project.id ? detail.project : item)),
    );
    setActiveClipIndex((prev) =>
      detail.clips.length === 0 ? 0 : Math.min(prev, detail.clips.length - 1),
    );
  };

  const selectProject = useCallback(
    async (projectId: string) => {
      if (!accessToken) return;
      setLoadingDetail(true);
      setErrorMsg(null);
      setConfirmDeleteOpen(false);
      setRenaming(false);
      setIsPlayingSequence(false);
      setActiveClipIndex(0);
      try {
        const detail = await fetchProjectDetail(accessToken, projectId);
        applyDetailState(detail);
        setSearchParams({ project: projectId }, { replace: true });
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load project timeline.");
      } finally {
        setLoadingDetail(false);
      }
    },
    [accessToken, setSearchParams],
  );

  const loadProjects = useCallback(
    async (preferredId?: string | null) => {
      if (!accessToken) return;
      setLoadingList(true);
      setErrorMsg(null);
      try {
        const res = await fetchProjects(accessToken);
        setProjects(res.items);

        const candidateId =
          preferredId && res.items.some((p) => p.id === preferredId)
            ? preferredId
            : res.items[0]?.id;

        if (candidateId) {
          await selectProject(candidateId);
        } else {
          setSelectedDetail(null);
        }
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load projects.");
      } finally {
        setLoadingList(false);
      }
    },
    [accessToken, selectProject],
  );

  useEffect(() => {
    void loadProjects(requestedProjectId);
    // Initial load & when auth token becomes ready
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accessToken]);

  const loadLibrary = useCallback(async () => {
    if (!accessToken || !addMediaOpen) return;
    setLoadingLibrary(true);
    try {
      const res = await fetchMediaList(accessToken, {
        media_type: libraryFilter,
        limit: 50,
      });
      setLibraryItems(res.items);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load saved creations.");
    } finally {
      setLoadingLibrary(false);
    }
  }, [accessToken, addMediaOpen, libraryFilter]);

  useEffect(() => {
    void loadLibrary();
  }, [loadLibrary]);

  const clips = selectedDetail?.clips ?? [];
  const activeClip = clips[activeClipIndex] ?? null;

  const advanceSequenceClip = useCallback(() => {
    if (!clips.length) {
      setIsPlayingSequence(false);
      return;
    }
    setActiveClipIndex((prev) => {
      if (prev + 1 < clips.length) {
        return prev + 1;
      }
      setIsPlayingSequence(false);
      return 0;
    });
  }, [clips.length]);

  // Advance image slides automatically when playing sequence
  useEffect(() => {
    if (!isPlayingSequence || !activeClip) return;
    if (activeClip.media.media_type !== "image") return;

    const spanSeconds =
      activeClip.trim_end_seconds !== null &&
      activeClip.trim_end_seconds > activeClip.trim_start_seconds
        ? activeClip.trim_end_seconds - activeClip.trim_start_seconds
        : 3;

    const timer = window.setTimeout(() => {
      advanceSequenceClip();
    }, Math.max(1000, Math.round(spanSeconds * 1000)));

    return () => window.clearTimeout(timer);
  }, [activeClip, advanceSequenceClip, isPlayingSequence]);

  // Seek trimmed start and auto-play active video when playing sequence
  useEffect(() => {
    const videoEl = previewVideoRef.current;
    if (!videoEl || !activeClip || activeClip.media.media_type !== "video") return;

    const startTime = Math.max(0, activeClip.trim_start_seconds || 0);
    if (Number.isFinite(videoEl.duration) && videoEl.duration > 0) {
      videoEl.currentTime = Math.min(startTime, Math.max(0, videoEl.duration - 0.1));
    }
    if (isPlayingSequence) {
      void videoEl.play().catch(() => {
        // Ignore browser autoplay block if triggered programmatically
      });
    } else {
      videoEl.pause();
    }
  }, [activeClip, isPlayingSequence]);

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!accessToken || !newTitle.trim()) return;
    setBusyAction(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const created = await createProject(accessToken, {
        title: newTitle.trim(),
        description: newDescription.trim() || null,
      });
      setProjects((prev) => [created.project, ...prev]);
      applyDetailState(created);
      setSearchParams({ project: created.project.id }, { replace: true });
      setNewTitle("");
      setNewDescription("");
      setShowCreateForm(false);
      setNoticeMsg(`Created project "${created.project.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not create project.");
    } finally {
      setBusyAction(false);
    }
  };

  const handleSaveRename = async () => {
    if (!accessToken || !selectedDetail || !renameTitle.trim()) return;
    setBusyAction(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const updated = await updateProject(accessToken, selectedDetail.project.id, {
        title: renameTitle.trim(),
        description: renameDescription.trim() || null,
      });
      applyDetailState(updated);
      setRenaming(false);
      setNoticeMsg(`Renamed project to "${updated.project.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not rename project.");
    } finally {
      setBusyAction(false);
    }
  };

  const handleDeleteProject = async () => {
    if (!accessToken || !selectedDetail) return;
    const deletedTitle = selectedDetail.project.title;
    setBusyAction(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const res = await deleteProject(accessToken, selectedDetail.project.id);
      setConfirmDeleteOpen(false);
      setNoticeMsg(
        `Deleted project "${deletedTitle}". All saved images and videos remain safe in My Creations (${res.removed_clip_links_count} timeline link(s) removed).`,
      );
      await loadProjects(null);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not delete project.");
    } finally {
      setBusyAction(false);
    }
  };

  const handleAddMediaAsset = async (assetId: string) => {
    if (!accessToken || !selectedDetail) return;
    setAddingAssetId(assetId);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const updated = await addProjectClip(accessToken, selectedDetail.project.id, {
        media_asset_id: assetId,
      });
      applyDetailState(updated);
      setNoticeMsg(`Added clip to "${updated.project.title}".`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not add media clip.");
    } finally {
      setAddingAssetId(null);
    }
  };

  const handleMoveClip = async (index: number, direction: -1 | 1) => {
    if (!accessToken || !selectedDetail) return;
    const targetIndex = index + direction;
    if (targetIndex < 0 || targetIndex >= selectedDetail.clips.length) return;

    const nextOrder = [...selectedDetail.clips];
    const [moved] = nextOrder.splice(index, 1);
    nextOrder.splice(targetIndex, 0, moved);

    setBusyAction(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const updated = await reorderProjectClips(
        accessToken,
        selectedDetail.project.id,
        nextOrder.map((clip) => clip.id),
      );
      applyDetailState(updated);
      setActiveClipIndex(targetIndex);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not reorder clips.");
    } finally {
      setBusyAction(false);
    }
  };

  const handleRemoveClip = async (clipId: string) => {
    if (!accessToken || !selectedDetail) return;
    setBusyAction(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const updated = await removeProjectClip(
        accessToken,
        selectedDetail.project.id,
        clipId,
      );
      applyDetailState(updated);
      setNoticeMsg("Removed clip from project. Your saved media stays intact in My Creations.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not remove clip.");
    } finally {
      setBusyAction(false);
    }
  };

  const selectedProject = selectedDetail?.project ?? null;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Workspace"
        title="My Projects"
        description="Organize your existing AI images and videos into multi-clip storyboard timelines without deleting saved media or spending extra credits."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={loadingList}
              onClick={() => void loadProjects(selectedProject?.id ?? null)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-700 bg-zinc-800 px-3 py-2 text-xs font-medium text-zinc-100 hover:bg-zinc-700 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingList ? "animate-spin" : ""}`} />
              <span>Refresh</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setShowCreateForm((v) => !v);
                setErrorMsg(null);
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-500 px-3.5 py-2 text-xs font-medium text-white shadow-sm hover:bg-indigo-400"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>New Project</span>
            </button>
          </div>
        }
      />

      {errorMsg && (
        <div className="flex items-start gap-2.5 rounded-2xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <span>{errorMsg}</span>
        </div>
      )}

      {noticeMsg && (
        <div className="flex items-center justify-between gap-2.5 rounded-2xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200">
          <div className="flex items-center gap-2">
            <Check className="h-4 w-4 shrink-0 text-emerald-400" />
            <span>{noticeMsg}</span>
          </div>
          <button
            type="button"
            onClick={() => setNoticeMsg(null)}
            className="rounded-md p-1 text-emerald-300/80 hover:bg-emerald-500/20"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {showCreateForm && (
        <SurfaceCard className="p-5">
          <form onSubmit={handleCreateProject} className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-zinc-100">Create New Project</h2>
              <button
                type="button"
                onClick={() => setShowCreateForm(false)}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="new-project-title"
                  className="mb-1 block text-xs font-medium text-zinc-300"
                >
                  Project Title
                </label>
                <input
                  id="new-project-title"
                  type="text"
                  required
                  maxLength={100}
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="e.g., Futuristic Monsoon Reel"
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3.5 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-indigo-500/60 focus:outline-none"
                />
              </div>
              <div>
                <label
                  htmlFor="new-project-desc"
                  className="mb-1 block text-xs font-medium text-zinc-300"
                >
                  Description (optional)
                </label>
                <input
                  id="new-project-desc"
                  type="text"
                  maxLength={500}
                  value={newDescription}
                  onChange={(e) => setNewDescription(e.target.value)}
                  placeholder="Short note about scenes or sequence"
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3.5 py-2 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-indigo-500/60 focus:outline-none"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowCreateForm(false)}
                className="rounded-xl border border-zinc-800 px-3.5 py-2 text-xs text-zinc-300 hover:bg-zinc-900"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={busyAction || !newTitle.trim()}
                className="rounded-xl bg-indigo-500 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-400 disabled:opacity-50"
              >
                {busyAction ? "Creating..." : "Create Project"}
              </button>
            </div>
          </form>
        </SurfaceCard>
      )}

      <div className="grid gap-6 lg:grid-cols-[290px_1fr]">
        {/* Project List Sidebar */}
        <SurfaceCard className="h-fit p-4">
          <div className="mb-3 flex items-center justify-between px-1">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
              All Projects ({projects.length})
            </h2>
          </div>

          <div className="space-y-2">
            {projects.map((proj) => {
              const isSelected = selectedProject?.id === proj.id;
              return (
                <button
                  key={proj.id}
                  type="button"
                  onClick={() => void selectProject(proj.id)}
                  className={`flex w-full items-center gap-3 rounded-xl border p-2.5 text-left transition ${
                    isSelected
                      ? "border-indigo-500/50 bg-indigo-500/10 text-zinc-50"
                      : "border-zinc-800/80 bg-zinc-950/60 text-zinc-300 hover:border-zinc-700 hover:bg-zinc-900"
                  }`}
                >
                  <div className="flex h-11 w-11 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-zinc-800 bg-zinc-900">
                    {proj.cover_preview_url ? (
                      proj.cover_media_type === "video" ? (
                        <video
                          src={proj.cover_preview_url}
                          muted
                          playsInline
                          preload="metadata"
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <img
                          src={proj.cover_preview_url}
                          alt={proj.title}
                          className="h-full w-full object-cover"
                        />
                      )
                    ) : (
                      <FolderKanban className="h-4 w-4 text-zinc-500" />
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate text-xs font-semibold">{proj.title}</span>
                      {proj.is_default && (
                        <span className="shrink-0 rounded-full border border-indigo-500/30 bg-indigo-500/15 px-1.5 py-0.5 text-[9px] font-medium text-indigo-300">
                          Default
                        </span>
                      )}
                    </div>
                    <p className="mt-0.5 text-[11px] text-zinc-500">
                      {proj.clip_count} {proj.clip_count === 1 ? "clip" : "clips"}
                    </p>
                  </div>
                </button>
              );
            })}
          </div>
        </SurfaceCard>

        {/* Active Project Workspace */}
        <div className="space-y-5">
          {loadingDetail && !selectedProject ? (
            <SurfaceCard className="p-8 text-center text-xs text-zinc-400">
              Loading project workspace...
            </SurfaceCard>
          ) : selectedProject ? (
            <>
              {/* Project Header & Actions */}
              <SurfaceCard className="p-5">
                {renaming ? (
                  <div className="space-y-3">
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <label
                          htmlFor="rename-title"
                          className="mb-1 block text-xs font-medium text-zinc-300"
                        >
                          Title
                        </label>
                        <input
                          id="rename-title"
                          type="text"
                          maxLength={100}
                          value={renameTitle}
                          onChange={(e) => setRenameTitle(e.target.value)}
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                        />
                      </div>
                      <div>
                        <label
                          htmlFor="rename-desc"
                          className="mb-1 block text-xs font-medium text-zinc-300"
                        >
                          Description
                        </label>
                        <input
                          id="rename-desc"
                          type="text"
                          maxLength={500}
                          value={renameDescription}
                          onChange={(e) => setRenameDescription(e.target.value)}
                          className="w-full rounded-xl border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
                        />
                      </div>
                    </div>
                    <div className="flex justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setRenaming(false)}
                        className="rounded-xl border border-zinc-800 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-900"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        disabled={busyAction || !renameTitle.trim()}
                        onClick={() => void handleSaveRename()}
                        className="rounded-xl bg-indigo-500 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-400 disabled:opacity-50"
                      >
                        Save Changes
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="text-lg font-semibold text-zinc-100">
                          {selectedProject.title}
                        </h2>
                        {selectedProject.is_default && (
                          <span className="rounded-full border border-indigo-500/30 bg-indigo-500/15 px-2 py-0.5 text-[10px] font-medium text-indigo-300">
                            Default workspace project
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-zinc-400">
                        {selectedProject.description ||
                          "No description yet. Add saved images or videos to build your clip sequence."}
                      </p>
                      <p className="text-[11px] text-zinc-500">
                        {clips.length} {clips.length === 1 ? "clip" : "clips"} · Updated{" "}
                        {formatTimestamp(selectedProject.updated_at)}
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setAddMediaOpen(true)}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-500 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-400"
                      >
                        <FolderPlus className="h-3.5 w-3.5" />
                        <span>Add Existing Media</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setRenameTitle(selectedProject.title);
                          setRenameDescription(selectedProject.description || "");
                          setRenaming(true);
                        }}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-700 bg-zinc-800 px-3 py-2 text-xs font-medium text-zinc-100 hover:bg-zinc-700"
                      >
                        <Edit3 className="h-3.5 w-3.5" />
                        <span>Rename</span>
                      </button>
                      <button
                        type="button"
                        disabled={selectedProject.is_default || busyAction}
                        title={
                          selectedProject.is_default
                            ? "Default workspace project cannot be deleted."
                            : "Delete custom project (saved media stays in My Creations)"
                        }
                        onClick={() => setConfirmDeleteOpen((v) => !v)}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-2 text-xs font-medium text-rose-400 hover:border-rose-500/40 hover:bg-rose-500/10 disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        <span>Delete</span>
                      </button>
                    </div>
                  </div>
                )}

                {confirmDeleteOpen && !selectedProject.is_default && (
                  <div className="mt-4 flex flex-col gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 sm:flex-row sm:items-center sm:justify-between">
                    <div className="text-xs text-rose-200">
                      <p className="font-semibold">Delete "{selectedProject.title}"?</p>
                      <p className="mt-0.5 text-rose-200/80">
                        Only this project container and clip ordering will be deleted. All
                        generated images and videos remain safe in My Creations.
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteOpen(false)}
                        className="rounded-xl border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-200"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        disabled={busyAction}
                        onClick={() => void handleDeleteProject()}
                        className="rounded-xl bg-rose-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
                      >
                        {busyAction ? "Deleting..." : "Confirm Delete"}
                      </button>
                    </div>
                  </div>
                )}
              </SurfaceCard>

              {/* Sequence Preview Stage */}
              {clips.length > 0 && activeClip && (
                <SurfaceCard className="p-5">
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Layers className="h-4 w-4 text-indigo-400" />
                      <h3 className="text-sm font-semibold text-zinc-100">
                        Sequence Preview ({activeClipIndex + 1} / {clips.length})
                      </h3>
                      <span className="rounded-full border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-[10px] font-medium uppercase text-zinc-300">
                        {activeClip.media.media_type}
                      </span>
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={clips.length <= 1}
                        onClick={() => {
                          setIsPlayingSequence(false);
                          setActiveClipIndex((i) => (i > 0 ? i - 1 : clips.length - 1));
                        }}
                        className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800 disabled:opacity-40"
                        title="Previous clip"
                      >
                        <SkipBack className="h-3.5 w-3.5" />
                      </button>
                      {isPlayingSequence ? (
                        <button
                          type="button"
                          onClick={() => setIsPlayingSequence(false)}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/25"
                        >
                          <Square className="h-3 w-3" />
                          <span>Stop Sequence</span>
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setIsPlayingSequence(true)}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-400"
                        >
                          <Play className="h-3 w-3" />
                          <span>Play Sequence</span>
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={clips.length <= 1}
                        onClick={() => {
                          setIsPlayingSequence(false);
                          setActiveClipIndex((i) => (i + 1 < clips.length ? i + 1 : 0));
                        }}
                        className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800 disabled:opacity-40"
                        title="Next clip"
                      >
                        <SkipForward className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  <div className="flex max-h-[380px] items-center justify-center overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950 p-2">
                    {activeClip.media.preview_url ? (
                      activeClip.media.media_type === "video" ? (
                        <video
                          key={activeClip.id}
                          ref={previewVideoRef}
                          src={activeClip.media.preview_url}
                          controls
                          playsInline
                          onLoadedMetadata={(e) => {
                            const start = Math.max(0, activeClip.trim_start_seconds || 0);
                            if (start > 0 && start < e.currentTarget.duration) {
                              e.currentTarget.currentTime = start;
                            }
                            if (isPlayingSequence) {
                              void e.currentTarget.play().catch(() => {});
                            }
                          }}
                          onTimeUpdate={(e) => {
                            const end = activeClip.trim_end_seconds;
                            if (
                              isPlayingSequence &&
                              end !== null &&
                              end !== undefined &&
                              e.currentTarget.currentTime >= end
                            ) {
                              e.currentTarget.pause();
                              advanceSequenceClip();
                            }
                          }}
                          onEnded={() => {
                            if (isPlayingSequence) {
                              advanceSequenceClip();
                            }
                          }}
                          className="max-h-[350px] w-full rounded-lg bg-black object-contain"
                        />
                      ) : (
                        <img
                          src={activeClip.media.preview_url}
                          alt={activeClip.media.prompt_snapshot}
                          className="max-h-[350px] w-full rounded-lg object-contain"
                        />
                      )
                    ) : (
                      <div className="py-16 text-xs text-zinc-500">
                        {activeClip.media.preview_error || "Preview unavailable"}
                      </div>
                    )}
                  </div>

                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-zinc-400">
                    <span className="line-clamp-1">{activeClip.media.prompt_snapshot}</span>
                    <span className="text-[11px] text-zinc-500">
                      Instant browser storyboard preview across saved clips (no extra AI calls)
                    </span>
                  </div>
                </SurfaceCard>
              )}

              {/* Ordered Clip Timeline */}
              <SurfaceCard className="p-5">
                <div className="mb-4 flex items-center justify-between">
                  <div>
                    <h3 className="text-sm font-semibold text-zinc-100">Clip Timeline</h3>
                    <p className="text-[11px] text-zinc-500">
                      Reorder clips up/down or remove clips cleanly (clip trim is Coming soon).
                    </p>
                  </div>
                </div>

                {clips.length === 0 ? (
                  <EmptyStateCard
                    icon={Film}
                    title="No clips in this project yet"
                    description="Add any of your already generated images or videos from My Creations to assemble an ordered sequence without spending credits."
                    action={
                      <button
                        type="button"
                        onClick={() => setAddMediaOpen(true)}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-500 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-400"
                      >
                        <FolderPlus className="h-3.5 w-3.5" />
                        <span>Add Existing Media</span>
                      </button>
                    }
                  />
                ) : (
                  <div className="space-y-3">
                    {clips.map((clip, idx) => {
                      const isActive = idx === activeClipIndex;
                      return (
                        <div
                          key={clip.id}
                          className={`rounded-2xl border p-3.5 transition ${
                            isActive
                              ? "border-indigo-500/40 bg-indigo-500/5"
                              : "border-zinc-800 bg-zinc-950/60"
                          }`}
                        >
                          <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
                            <button
                              type="button"
                              onClick={() => {
                                setIsPlayingSequence(false);
                                setActiveClipIndex(idx);
                              }}
                              className="group relative h-20 w-full shrink-0 overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900 sm:w-32"
                            >
                              {clip.media.preview_url ? (
                                clip.media.media_type === "video" ? (
                                  <video
                                    src={clip.media.preview_url}
                                    muted
                                    playsInline
                                    preload="metadata"
                                    className="h-full w-full object-cover"
                                  />
                                ) : (
                                  <img
                                    src={clip.media.preview_url}
                                    alt={clip.media.prompt_snapshot}
                                    className="h-full w-full object-cover"
                                  />
                                )
                              ) : (
                                <div className="flex h-full w-full items-center justify-center text-[11px] text-zinc-500">
                                  No preview
                                </div>
                              )}
                              <span className="absolute left-1.5 top-1.5 rounded-md bg-zinc-950/85 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-zinc-100">
                                #{idx + 1}
                              </span>
                            </button>

                            <div className="min-w-0 flex-1 space-y-2">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="inline-flex items-center gap-1 rounded-full border border-zinc-700 bg-zinc-900 px-2 py-0.5 text-[10px] font-medium uppercase text-zinc-300">
                                  {clip.media.media_type === "video" ? (
                                    <Video className="h-3 w-3 text-indigo-400" />
                                  ) : (
                                    <Image className="h-3 w-3 text-indigo-400" />
                                  )}
                                  <span>{clip.media.media_type}</span>
                                </span>
                                <span className="text-[11px] text-zinc-500">
                                  {clip.media.aspect_ratio || "—"} ·{" "}
                                  {clip.media.duration_seconds
                                    ? `${clip.media.duration_seconds}s`
                                    : "Still image"}{" "}
                                  · {formatBytes(clip.media.file_size_bytes)}
                                </span>
                              </div>
                              <p className="line-clamp-1 text-xs font-medium text-zinc-200">
                                {clip.media.prompt_snapshot}
                              </p>

                              {/* Clip Trim postponed -> marked Coming soon */}
                              <div className="pt-0.5">
                                <DisabledActionButton label="Trim (Coming soon)" icon={Scissors} />
                              </div>
                            </div>

                            {/* Reorder & Remove Actions */}
                            <div className="flex shrink-0 items-center gap-1.5 sm:flex-col sm:items-end">
                              <div className="flex items-center gap-1">
                                <button
                                  type="button"
                                  disabled={idx === 0 || busyAction}
                                  onClick={() => void handleMoveClip(idx, -1)}
                                  title="Move clip earlier"
                                  className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-35"
                                >
                                  <ArrowUp className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  type="button"
                                  disabled={idx === clips.length - 1 || busyAction}
                                  onClick={() => void handleMoveClip(idx, 1)}
                                  title="Move clip later"
                                  className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-300 hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-35"
                                >
                                  <ArrowDown className="h-3.5 w-3.5" />
                                </button>
                              </div>
                              <button
                                type="button"
                                disabled={busyAction}
                                onClick={() => void handleRemoveClip(clip.id)}
                                title="Remove from project (does not delete saved media)"
                                className="inline-flex items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1 text-[11px] text-rose-400 hover:border-rose-500/40 hover:bg-rose-500/10 disabled:opacity-50"
                              >
                                <X className="h-3 w-3" />
                                <span>Remove</span>
                              </button>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </SurfaceCard>
            </>
          ) : (
            <EmptyStateCard
              icon={FolderKanban}
              title="No project selected"
              description="Select a project from the left or create a new project to start organizing your clips."
            />
          )}
        </div>
      </div>

      {/* Add Existing Media Picker Modal */}
      {addMediaOpen && selectedProject && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-xs">
          <div className="flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl">
            <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-4">
              <div>
                <h3 className="text-sm font-semibold text-zinc-100">
                  Add Saved Media to "{selectedProject.title}"
                </h3>
                <p className="text-[11px] text-zinc-400">
                  Uses your already saved images & videos from My Creations (no new AI calls).
                </p>
              </div>
              <button
                type="button"
                onClick={() => setAddMediaOpen(false)}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex items-center justify-between border-b border-zinc-800/80 px-5 py-2.5">
              <div className="inline-flex rounded-xl border border-zinc-800 bg-zinc-900/70 p-1">
                {(["all", "image", "video"] as const).map((tab) => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setLibraryFilter(tab)}
                    className={`rounded-lg px-3 py-1 text-xs font-medium capitalize transition ${
                      libraryFilter === tab
                        ? "bg-zinc-800 text-zinc-50"
                        : "text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    {tab === "all" ? "All Media" : `${tab}s`}
                  </button>
                ))}
              </div>
              <span className="text-[11px] text-zinc-500">
                {libraryItems.length} available
              </span>
            </div>

            <div className="overflow-y-auto p-5">
              {loadingLibrary ? (
                <div className="flex items-center justify-center gap-2 py-12 text-xs text-zinc-400">
                  <RefreshCw className="h-4 w-4 animate-spin text-indigo-400" />
                  <span>Loading saved creations...</span>
                </div>
              ) : libraryItems.length === 0 ? (
                <EmptyStateCard
                  icon={Film}
                  title="No saved media found"
                  description="Generate images or videos first, then add them into any project timeline."
                />
              ) : (
                <div className="grid gap-4 sm:grid-cols-2 md:grid-cols-3">
                  {libraryItems.map((asset) => (
                    <div
                      key={asset.id}
                      className="flex flex-col overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/60"
                    >
                      <div className="relative aspect-video w-full overflow-hidden bg-zinc-950">
                        {asset.preview_url ? (
                          asset.media_type === "video" ? (
                            <video
                              src={asset.preview_url}
                              muted
                              playsInline
                              preload="metadata"
                              className="h-full w-full object-cover"
                            />
                          ) : (
                            <img
                              src={asset.preview_url}
                              alt={asset.prompt_snapshot}
                              className="h-full w-full object-cover"
                            />
                          )
                        ) : (
                          <div className="flex h-full items-center justify-center text-[11px] text-zinc-500">
                            No preview
                          </div>
                        )}
                        <span className="absolute left-2 top-2 rounded-md bg-zinc-950/85 px-1.5 py-0.5 text-[10px] font-medium uppercase text-zinc-200">
                          {asset.media_type}
                        </span>
                      </div>
                      <div className="flex flex-1 flex-col justify-between gap-2 p-3">
                        <p className="line-clamp-2 text-[11px] text-zinc-200">
                          {asset.prompt_snapshot}
                        </p>
                        <button
                          type="button"
                          disabled={addingAssetId === asset.id}
                          onClick={() => void handleAddMediaAsset(asset.id)}
                          className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-1.5 text-[11px] font-medium text-white hover:bg-indigo-400 disabled:opacity-50"
                        >
                          <Plus className="h-3.5 w-3.5" />
                          <span>
                            {addingAssetId === asset.id ? "Adding..." : "Add to Project"}
                          </span>
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
