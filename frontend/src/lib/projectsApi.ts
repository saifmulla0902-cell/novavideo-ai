import { API_BASE_URL, type MediaAssetOut } from "./api";

export interface ProjectOut {
  id: string;
  title: string;
  description: string | null;
  is_default: boolean;
  clip_count: number;
  cover_preview_url: string | null;
  cover_media_type: "image" | "video" | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectClipOut {
  id: string;
  project_id: string;
  media_asset_id: string;
  position: number;
  trim_start_seconds: number;
  trim_end_seconds: number | null;
  created_at: string;
  updated_at: string;
  media: MediaAssetOut;
}

export interface ProjectDetailOut {
  project: ProjectOut;
  clips: ProjectClipOut[];
}

export interface ProjectListResponse {
  items: ProjectOut[];
  total: number;
}

export interface ProjectDeleteResponse {
  deleted_project_id: string;
  detached_media_count: number;
  removed_clip_links_count: number;
  media_deleted: boolean;
}

async function parseProjectApiError(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as {
      detail?: string | Array<{ msg?: string; message?: string }>;
    };
    if (typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
    if (Array.isArray(data.detail) && data.detail.length > 0) {
      return data.detail
        .map((item) => item.msg || item.message || JSON.stringify(item))
        .join("; ");
    }
  } catch {
    // Fall back to HTTP status label
  }
  return `Request failed with status ${response.status}`;
}

async function projectRequest<T>(
  path: string,
  accessToken: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${accessToken}`,
      ...(init.headers || {}),
    },
  });
  if (!response.ok) {
    throw new Error(await parseProjectApiError(response));
  }
  return (await response.json()) as T;
}

export async function fetchProjects(accessToken: string): Promise<ProjectListResponse> {
  return projectRequest<ProjectListResponse>("/api/v1/projects", accessToken);
}

export async function createProject(
  accessToken: string,
  payload: { title: string; description?: string | null },
): Promise<ProjectDetailOut> {
  return projectRequest<ProjectDetailOut>("/api/v1/projects", accessToken, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function fetchProjectDetail(
  accessToken: string,
  projectId: string,
): Promise<ProjectDetailOut> {
  return projectRequest<ProjectDetailOut>(`/api/v1/projects/${projectId}`, accessToken);
}

export async function updateProject(
  accessToken: string,
  projectId: string,
  payload: { title?: string; description?: string | null },
): Promise<ProjectDetailOut> {
  return projectRequest<ProjectDetailOut>(`/api/v1/projects/${projectId}`, accessToken, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function deleteProject(
  accessToken: string,
  projectId: string,
): Promise<ProjectDeleteResponse> {
  return projectRequest<ProjectDeleteResponse>(`/api/v1/projects/${projectId}`, accessToken, {
    method: "DELETE",
  });
}

export async function addProjectClip(
  accessToken: string,
  projectId: string,
  payload: {
    media_asset_id: string;
    trim_start_seconds?: number;
    trim_end_seconds?: number | null;
  },
): Promise<ProjectDetailOut> {
  return projectRequest<ProjectDetailOut>(`/api/v1/projects/${projectId}/clips`, accessToken, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function reorderProjectClips(
  accessToken: string,
  projectId: string,
  clipIds: string[],
): Promise<ProjectDetailOut> {
  return projectRequest<ProjectDetailOut>(
    `/api/v1/projects/${projectId}/clips/reorder`,
    accessToken,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clip_ids: clipIds }),
    },
  );
}

export async function updateProjectClip(
  accessToken: string,
  projectId: string,
  clipId: string,
  payload: {
    trim_start_seconds?: number;
    trim_end_seconds?: number | null;
  },
): Promise<ProjectDetailOut> {
  return projectRequest<ProjectDetailOut>(
    `/api/v1/projects/${projectId}/clips/${clipId}`,
    accessToken,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

export async function removeProjectClip(
  accessToken: string,
  projectId: string,
  clipId: string,
): Promise<ProjectDetailOut> {
  return projectRequest<ProjectDetailOut>(
    `/api/v1/projects/${projectId}/clips/${clipId}`,
    accessToken,
    {
      method: "DELETE",
    },
  );
}
