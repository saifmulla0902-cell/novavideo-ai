import { useCallback, useEffect, useState } from "react";
import { AlertCircle, FolderPlus, Plus, RefreshCw, X } from "lucide-react";
import type { MediaAssetOut } from "../lib/api";
import {
  addProjectClip,
  createProject,
  fetchProjects,
  type ProjectOut,
} from "../lib/projectsApi";

interface AddToProjectModalProps {
  accessToken: string | undefined;
  mediaItem: MediaAssetOut | null;
  onClose: () => void;
  onAdded: (projectTitle: string, projectId: string) => void;
}

export function AddToProjectModal({
  accessToken,
  mediaItem,
  onClose,
  onAdded,
}: AddToProjectModalProps) {
  const [projects, setProjects] = useState<ProjectOut[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [newTitle, setNewTitle] = useState("");
  const [creatingNew, setCreatingNew] = useState(false);
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadList = useCallback(async () => {
    if (!accessToken || !mediaItem) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetchProjects(accessToken);
      setProjects(res.items);
      if (res.items.length > 0) {
        setSelectedProjectId((prev) =>
          res.items.some((p) => p.id === prev) ? prev : res.items[0].id,
        );
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load projects.");
    } finally {
      setLoading(false);
    }
  }, [accessToken, mediaItem]);

  useEffect(() => {
    if (mediaItem) {
      setCreatingNew(false);
      setNewTitle("");
      void loadList();
    }
  }, [loadList, mediaItem]);

  if (!mediaItem) return null;

  const handleConfirmAdd = async () => {
    if (!accessToken) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      let targetProjectId = selectedProjectId;
      let targetProjectTitle =
        projects.find((p) => p.id === selectedProjectId)?.title ?? "Project";

      if (creatingNew) {
        const cleaned = newTitle.trim();
        if (!cleaned) {
          setErrorMsg("Enter a project title or choose an existing project.");
          setSubmitting(false);
          return;
        }
        const created = await createProject(accessToken, { title: cleaned });
        targetProjectId = created.project.id;
        targetProjectTitle = created.project.title;
      } else if (!targetProjectId) {
        setErrorMsg("Please select a project.");
        setSubmitting(false);
        return;
      }

      await addProjectClip(accessToken, targetProjectId, {
        media_asset_id: mediaItem.id,
      });
      onAdded(targetProjectTitle, targetProjectId);
      onClose();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not add clip to project.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-xs">
      <div className="w-full max-w-md space-y-4 rounded-2xl border border-zinc-800 bg-zinc-950 p-5 shadow-2xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <FolderPlus className="h-4 w-4 text-indigo-400" />
            <h3 className="text-sm font-semibold text-zinc-100">Add Media to Project</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-3">
          <p className="text-[11px] font-medium uppercase tracking-wider text-zinc-400">
            Selected {mediaItem.media_type}
          </p>
          <p className="mt-1 line-clamp-2 text-xs text-zinc-200">{mediaItem.prompt_snapshot}</p>
        </div>

        {errorMsg && (
          <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <span>{errorMsg}</span>
          </div>
        )}

        {loading ? (
          <div className="flex items-center justify-center gap-2 py-6 text-xs text-zinc-400">
            <RefreshCw className="h-4 w-4 animate-spin text-indigo-400" />
            <span>Loading projects...</span>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <label
                htmlFor="modal-project-select"
                className="text-xs font-medium text-zinc-300"
              >
                {creatingNew ? "New Project Title" : "Choose Project"}
              </label>
              <button
                type="button"
                onClick={() => setCreatingNew((v) => !v)}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-400 hover:text-indigo-300"
              >
                <Plus className="h-3 w-3" />
                <span>{creatingNew ? "Use existing project" : "Create new project"}</span>
              </button>
            </div>

            {creatingNew ? (
              <input
                type="text"
                maxLength={100}
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                placeholder="e.g., Monsoon Neon Short"
                className="w-full rounded-xl border border-zinc-800 bg-zinc-900 px-3.5 py-2.5 text-xs text-zinc-100 placeholder:text-zinc-600 focus:border-indigo-500/60 focus:outline-none"
              />
            ) : (
              <select
                id="modal-project-select"
                value={selectedProjectId}
                onChange={(e) => setSelectedProjectId(e.target.value)}
                className="w-full rounded-xl border border-zinc-800 bg-zinc-900 px-3.5 py-2.5 text-xs text-zinc-100 focus:border-indigo-500/60 focus:outline-none"
              >
                {projects.map((proj) => (
                  <option key={proj.id} value={proj.id}>
                    {proj.title} ({proj.clip_count} {proj.clip_count === 1 ? "clip" : "clips"})
                  </option>
                ))}
              </select>
            )}
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-zinc-800 px-3.5 py-2 text-xs text-zinc-300 hover:bg-zinc-900"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={loading || submitting}
            onClick={() => void handleConfirmAdd()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-500 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-400 disabled:opacity-50"
          >
            <FolderPlus className="h-3.5 w-3.5" />
            <span>{submitting ? "Adding..." : "Add to Project"}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
