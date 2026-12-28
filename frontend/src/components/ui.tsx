import { useState, type ReactNode } from "react";
import { Film, Lock, User, type LucideIcon } from "lucide-react";

export function BrandMark({ compact = false }: { compact?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500/25 via-zinc-800 to-zinc-900 text-indigo-400 ring-1 ring-indigo-500/30 shadow-sm">
        <Film className="h-4 w-4" />
      </span>
      {!compact && (
        <span className="flex items-baseline gap-1.5 font-semibold tracking-tight text-zinc-100">
          <span>NovaVideo</span>
          <span className="text-xs font-medium text-indigo-400">AI</span>
        </span>
      )}
    </span>
  );
}

export function UserAvatar({
  src,
  name,
  email,
  size = "md",
}: {
  src?: string | null;
  name?: string | null;
  email?: string | null;
  size?: "sm" | "md" | "lg";
}) {
  const [imgFailed, setImgFailed] = useState(false);

  const dims =
    size === "sm" ? "h-8 w-8 text-xs" : size === "lg" ? "h-16 w-16 text-lg" : "h-10 w-10 text-sm";

  const label = (name || email || "").trim();
  const initial = label ? label[0].toUpperCase() : null;

  if (src && !imgFailed) {
    return (
      <img
        src={src}
        alt={name || email || "User profile picture"}
        referrerPolicy="no-referrer"
        onError={() => setImgFailed(true)}
        className={`${dims} shrink-0 rounded-full border border-zinc-700 object-cover`}
      />
    );
  }

  return (
    <div
      className={`${dims} flex shrink-0 items-center justify-center rounded-full border border-zinc-800 bg-zinc-950 font-semibold text-indigo-300`}
    >
      {initial ?? <User className="h-4 w-4 text-zinc-400" />}
    </div>
  );
}

export function ComingSoonBadge({ label = "Coming soon" }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-zinc-700/80 bg-zinc-800/80 px-2.5 py-0.5 text-[11px] font-medium text-zinc-300">
      <Lock className="h-3 w-3 text-zinc-400" />
      {label}
    </span>
  );
}

export function SurfaceCard({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`rounded-2xl border border-zinc-800/80 bg-zinc-900/60 shadow-sm backdrop-blur-sm ${className}`}
    >
      {children}
    </section>
  );
}

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-4 border-b border-zinc-800/80 pb-6 sm:flex-row sm:items-end sm:justify-between">
      <div>
        {eyebrow && (
          <p className="text-xs font-medium uppercase tracking-wider text-indigo-400">{eyebrow}</p>
        )}
        <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-zinc-50 sm:text-3xl">
          {title}
        </h1>
        <p className="mt-1.5 max-w-2xl text-sm text-zinc-400">{description}</p>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
    </div>
  );
}

export function EmptyStateCard({
  icon: Icon,
  title,
  description,
  badge,
  action,
}: {
  icon: LucideIcon;
  title: string;
  description: string;
  badge?: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-zinc-800 bg-zinc-950/50 px-6 py-12 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-zinc-800 bg-zinc-900 text-zinc-400">
        <Icon className="h-5 w-5" />
      </div>
      {badge && (
        <div className="mt-4">
          <ComingSoonBadge label={badge} />
        </div>
      )}
      <h3 className="mt-3 text-base font-medium text-zinc-100">{title}</h3>
      <p className="mt-1.5 max-w-md text-sm text-zinc-400">{description}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function DisabledActionButton({
  label,
  icon: Icon,
  variant = "secondary",
  fullWidth = false,
}: {
  label: string;
  icon?: LucideIcon;
  variant?: "primary" | "secondary";
  fullWidth?: boolean;
}) {
  const base =
    variant === "primary"
      ? "border-indigo-500/25 bg-indigo-500/15 text-indigo-200/70"
      : "border-zinc-800 bg-zinc-900/80 text-zinc-400";

  return (
    <button
      type="button"
      disabled
      aria-disabled="true"
      title="Coming soon"
      className={`inline-flex cursor-not-allowed items-center justify-center gap-2 rounded-xl border px-4 py-2.5 text-sm font-medium opacity-75 ${base} ${
        fullWidth ? "w-full" : ""
      }`}
    >
      {Icon ? <Icon className="h-4 w-4 shrink-0" /> : <Lock className="h-4 w-4 shrink-0" />}
      <span>{label}</span>
      <span className="rounded-md border border-zinc-700/70 bg-zinc-950/60 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-zinc-400">
        Coming soon
      </span>
    </button>
  );
}
