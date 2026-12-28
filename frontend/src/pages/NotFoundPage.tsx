import { Link } from "react-router";
import { ArrowLeft, Compass } from "lucide-react";
import { BrandMark, SurfaceCard } from "../components/ui";

export function NotFoundPage() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-zinc-950 px-4 text-zinc-100">
      <SurfaceCard className="w-full max-w-md p-8 text-center">
        <div className="flex justify-center">
          <BrandMark />
        </div>
        <div className="mx-auto mt-6 flex h-12 w-12 items-center justify-center rounded-2xl border border-zinc-800 bg-zinc-950 text-zinc-400">
          <Compass className="h-5 w-5" />
        </div>
        <h1 className="mt-4 text-xl font-semibold text-zinc-50">Page not found</h1>
        <p className="mt-2 text-sm text-zinc-400">
          The requested route does not exist in NovaVideo AI.
        </p>
        <div className="mt-6 flex flex-wrap justify-center gap-3">
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-800 bg-zinc-900 px-4 py-2 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Landing Page
          </Link>
          <Link
            to="/app/dashboard"
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-indigo-400"
          >
            Open Dashboard
          </Link>
        </div>
      </SurfaceCard>
    </div>
  );
}
