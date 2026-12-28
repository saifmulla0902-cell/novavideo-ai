import { FolderKanban, FolderPlus, Layers, Scissors } from "lucide-react";
import {
  ComingSoonBadge,
  DisabledActionButton,
  EmptyStateCard,
  PageHeader,
  SurfaceCard,
} from "../components/ui";

export function MyProjectsPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Workspace"
        title="My Projects"
        description="Organize generated media into projects, reorder sequence clips, and perform basic start/end trimming."
        actions={<DisabledActionButton label="New Project" icon={FolderPlus} variant="primary" />}
      />

      <div className="grid gap-4 sm:grid-cols-2">
        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-2 text-sm font-medium text-zinc-100">
              <Layers className="h-4 w-4 text-indigo-400" />
              Project Organization
            </span>
            <ComingSoonBadge label="Phase 7" />
          </div>
          <p className="mt-2 text-xs leading-relaxed text-zinc-400">
            Create, rename, and delete projects. Deleting a project never deletes shared media
            assets stored in your library.
          </p>
        </SurfaceCard>

        <SurfaceCard className="p-5">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-2 text-sm font-medium text-zinc-100">
              <Scissors className="h-4 w-4 text-indigo-400" />
              Scene Builder
            </span>
            <ComingSoonBadge label="Phase 7" />
          </div>
          <p className="mt-2 text-xs leading-relaxed text-zinc-400">
            Add clips from My Creations, reorder timeline clips, set basic trim start/end points,
            and preview sequences.
          </p>
        </SurfaceCard>
      </div>

      <SurfaceCard className="p-6">
        <EmptyStateCard
          icon={FolderKanban}
          badge="Phase 7 · Coming soon"
          title="No projects available yet"
          description='Authenticated users receive "My First Project" automatically in Phase 3, with full scene builder editing launching in Phase 7.'
        />
      </SurfaceCard>
    </div>
  );
}
