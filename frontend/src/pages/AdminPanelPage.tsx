import {
  Activity,
  Coins,
  Cpu,
  HardDrive,
  Lock,
  Server,
  Settings,
  Shield,
  SlidersHorizontal,
  Users,
} from "lucide-react";
import {
  ComingSoonBadge,
  DisabledActionButton,
  EmptyStateCard,
  PageHeader,
  SurfaceCard,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";

const ADMIN_METRICS = [
  { label: "Total Users", value: "—", icon: Users },
  { label: "Total Generations", value: "—", icon: Activity },
  { label: "Completed Jobs", value: "—", icon: Activity },
  { label: "Failed Jobs", value: "—", icon: Activity },
  { label: "Active Jobs", value: "—", icon: Activity },
  { label: "Provider Status", value: "—", icon: Server },
  { label: "GPU Monitoring", value: "—", icon: Cpu },
  { label: "Storage Usage", value: "—", icon: HardDrive },
];

const ADMIN_MODULES = [
  {
    title: "User Management",
    description: "Inspect user profiles, role assignments, and wallet states.",
    icon: Users,
  },
  {
    title: "Job Management",
    description: "Review active, failed, and completed jobs or manually trigger recovery.",
    icon: Activity,
  },
  {
    title: "Credit Adjustments",
    description: "Audited admin credit additions/deductions recorded in credit_ledger.",
    icon: Coins,
  },
  {
    title: "Pricing Settings",
    description: "Configure video and image credit pricing rules in pricing_settings.",
    icon: SlidersHorizontal,
  },
  {
    title: "System Settings",
    description: "Set app-wide daily image/video generation caps and concurrency limits.",
    icon: Settings,
  },
];

export function AdminPanelPage() {
  const { userState } = useAuth();
  const isAdmin = userState?.roles.includes("admin") ?? false;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration"
        title="Admin Panel"
        description="System-wide telemetry, user & job management, credit adjustments, pricing, and daily quota controls."
        actions={<ComingSoonBadge label="Phase 8 · Coming soon" />}
      />

      <SurfaceCard className="border-amber-500/20 bg-amber-500/5 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-amber-200/90">
          <span className="inline-flex items-center gap-2 font-medium">
            <Lock className="h-4 w-4 text-amber-300" />
            {isAdmin
              ? "Admin role verified. Admin endpoints activate in Phase 8."
              : "Access restricted: Your account does not hold the admin role. Backend enforcement activates in Phase 8."}
          </span>
          <ComingSoonBadge label={isAdmin ? "Phase 8" : "Role-Gated"} />
        </div>
      </SurfaceCard>

      {/* Telemetry KPI Grid (Empty values — zero fake metrics) */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {ADMIN_METRICS.map((metric) => {
          const Icon = metric.icon;
          return (
            <SurfaceCard key={metric.label} className="p-5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-zinc-400">{metric.label}</span>
                <Icon className="h-4 w-4 text-indigo-400" />
              </div>
              <p className="mt-3 font-mono text-2xl font-semibold text-zinc-100">{metric.value}</p>
              <p className="mt-1 text-[11px] text-zinc-500">Coming soon (Phase 8)</p>
            </SurfaceCard>
          );
        })}
      </div>

      {/* Disabled Management Sections */}
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {ADMIN_MODULES.map((mod) => {
          const Icon = mod.icon;
          return (
            <SurfaceCard key={mod.title} className="flex flex-col justify-between p-6">
              <div>
                <div className="flex items-center justify-between">
                  <span className="flex h-9 w-9 items-center justify-center rounded-xl border border-zinc-800 bg-zinc-950 text-indigo-400">
                    <Icon className="h-4 w-4" />
                  </span>
                  <ComingSoonBadge label="Phase 8" />
                </div>
                <h2 className="mt-4 text-sm font-semibold text-zinc-100">{mod.title}</h2>
                <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">{mod.description}</p>
              </div>
              <div className="mt-5">
                <DisabledActionButton label={`Open ${mod.title}`} icon={Shield} fullWidth />
              </div>
            </SurfaceCard>
          );
        })}
      </div>

      <SurfaceCard className="p-6">
        <EmptyStateCard
          icon={Shield}
          badge="Phase 8 · Coming soon"
          title="No admin telemetry loaded"
          description="Protected /api/v1/admin/* endpoints will populate real PostgreSQL stats, provider status, and storage metrics after Phase 8."
        />
      </SurfaceCard>
    </div>
  );
}
