import { Link } from "react-router";
import { Download, Eye, Film, FolderPlus, Trash2, Video } from "lucide-react";
import {
  ComingSoonBadge,
  DisabledActionButton,
  EmptyStateCard,
  PageHeader,
  SurfaceCard,
} from "../components/ui";

export function MyCreationsPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Library"
        title="My Creations"
        description="Browse saved cloud images and videos with thumbnails, original prompts, creation dates, duration, resolution, and aspect ratio."
        actions={<ComingSoonBadge label="Phases 5–6 · Coming soon" />}
      />

      {/* Action Capabilities Bar (Disabled until media exists) */}
      <SurfaceCard className="p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs text-zinc-400">
            Item actions available once cloud assets are created:
          </p>
          <div className="flex flex-wrap gap-2">
            <DisabledActionButton label="Preview" icon={Eye} />
            <DisabledActionButton label="Download" icon={Download} />
            <DisabledActionButton label="Add to project" icon={FolderPlus} />
            <DisabledActionButton label="Delete" icon={Trash2} />
          </div>
        </div>
      </SurfaceCard>

      {/* Metadata Schema Notice + Proper Empty State */}
      <SurfaceCard className="p-6">
        <EmptyStateCard
          icon={Film}
          badge="Automatic Cloud Saving · Phases 5–6"
          title="No creations saved yet"
          description="Every completed image or video will display its thumbnail, prompt, creation date, duration, resolution, and aspect ratio — accessible after logout and across devices via signed URLs."
          action={
            <div className="flex flex-wrap justify-center gap-3">
              <Link
                to="/app/video-studio"
                className="inline-flex items-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-4 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700"
              >
                <Video className="h-3.5 w-3.5 text-indigo-400" />
                Go to Video Studio
              </Link>
              <Link
                to="/app/image-studio"
                className="inline-flex items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-900 px-4 py-2 text-xs font-medium text-zinc-300 transition hover:bg-zinc-800"
              >
                Go to Image Studio
              </Link>
            </div>
          }
        />
      </SurfaceCard>
    </div>
  );
}
