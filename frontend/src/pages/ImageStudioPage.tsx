import { useState } from "react";
import { Download, Image, Sparkles, Upload } from "lucide-react";
import {
  ComingSoonBadge,
  DisabledActionButton,
  EmptyStateCard,
  PageHeader,
  SurfaceCard,
} from "../components/ui";

type ImageMode = "t2i" | "i2i";

export function ImageStudioPage() {
  const [mode, setMode] = useState<ImageMode>("t2i");

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Studio"
        title="Image Studio"
        description="Generate AI images with Cloudflare Workers AI (Phase 5) and edit existing images with Image-to-Image workflows (Phase 7)."
        actions={<ComingSoonBadge label="Phases 5 & 7 · Coming soon" />}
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
          <Image className="h-4 w-4" />
          <span>Text-to-Image</span>
          <span className="text-[10px] text-zinc-400">(Phase 5)</span>
        </button>
        <button
          type="button"
          onClick={() => setMode("i2i")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-medium transition sm:text-sm ${
            mode === "i2i"
              ? "bg-zinc-800 text-zinc-50 shadow-xs"
              : "text-zinc-400 hover:text-zinc-100"
          }`}
        >
          <Upload className="h-4 w-4" />
          <span>Image-to-Image</span>
          <span className="text-[10px] text-zinc-400">(Phase 7)</span>
        </button>
      </div>

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Controls Column */}
        <SurfaceCard className="space-y-5 p-6 lg:col-span-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-zinc-100">
              {mode === "t2i" ? "Text-to-Image Controls" : "Image-to-Image Editing Controls"}
            </h2>
            <ComingSoonBadge label="Coming soon" />
          </div>

          {mode === "i2i" && (
            <div>
              <label className="mb-1.5 block text-xs font-medium text-zinc-300">
                Source Image Upload
              </label>
              <div className="flex cursor-not-allowed flex-col items-center justify-center rounded-xl border border-dashed border-zinc-800 bg-zinc-950/60 px-4 py-6 text-center opacity-75">
                <Upload className="h-5 w-5 text-zinc-500" />
                <p className="mt-2 text-xs text-zinc-400">
                  Reference image upload activates in Phase 7 (FLUX.2 klein testing)
                </p>
                <div className="mt-2">
                  <ComingSoonBadge label="Coming soon" />
                </div>
              </div>
            </div>
          )}

          <div>
            <label htmlFor="image-prompt" className="mb-1.5 block text-xs font-medium text-zinc-300">
              Prompt Input
            </label>
            <textarea
              id="image-prompt"
              disabled
              rows={4}
              placeholder="Describe the image you want to create or edit (multilingual support in Phases 4–5)..."
              className="w-full cursor-not-allowed rounded-xl border border-zinc-800 bg-zinc-950/70 px-3.5 py-2.5 text-sm text-zinc-400 placeholder:text-zinc-600 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="image-quality" className="mb-1.5 block text-xs font-medium text-zinc-300">
              Quality Selection
            </label>
            <select
              id="image-quality"
              disabled
              className="w-full cursor-not-allowed rounded-xl border border-zinc-800 bg-zinc-950/70 px-3.5 py-2.5 text-xs text-zinc-400"
            >
              {mode === "t2i" ? (
                <>
                  <option>Standard (5 credits — Coming soon)</option>
                  <option>High-Quality (10 credits — Coming soon)</option>
                </>
              ) : (
                <option>Standard Editing (5 credits — Coming soon)</option>
              )}
            </select>
            <p className="mt-1.5 text-[11px] text-zinc-500">
              Cloudflare Workers AI FLUX.1 schnell starts in Phase 5; editing evaluates FLUX.2 klein
              in Phase 7.
            </p>
          </div>

          <div className="flex items-center justify-between rounded-xl border border-zinc-800 bg-zinc-950/80 px-4 py-3">
            <div>
              <p className="text-xs font-medium text-zinc-300">Credit Cost</p>
              <p className="text-[11px] text-zinc-500">Backend quote activates in Phase 4</p>
            </div>
            <span className="font-mono text-sm font-semibold text-zinc-200">— credits</span>
          </div>

          <DisabledActionButton
            label={mode === "t2i" ? "Generate Image" : "Apply AI Edit"}
            icon={Sparkles}
            variant="primary"
            fullWidth
          />
        </SurfaceCard>

        {/* Preview Column */}
        <SurfaceCard className="p-6 lg:col-span-7">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-sm font-semibold text-zinc-100">Image Preview</h2>
            <DisabledActionButton label="Download" icon={Download} />
          </div>

          <EmptyStateCard
            icon={Image}
            badge="Phase 5 · Coming soon"
            title="No image generated yet"
            description="Generated PNG/WebP outputs are stored automatically in private Supabase Storage and previewed here via signed URLs."
          />
        </SurfaceCard>
      </div>
    </div>
  );
}
