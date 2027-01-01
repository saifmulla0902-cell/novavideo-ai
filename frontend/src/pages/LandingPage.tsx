import { useState } from "react";
import { Link } from "react-router";
import {
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Cloud,
  Coins,
  Film,
  Globe,
  Image,
  Layers,
  LogIn,
  ShieldCheck,
  Sparkles,
  Video,
} from "lucide-react";
import { BrandMark, ComingSoonBadge, SurfaceCard } from "../components/ui";
import { useAuth } from "../context/AuthContext";

const FEATURES = [
  {
    icon: Video,
    title: "Text-to-Video & Image-to-Video",
    description:
      "Queue real Wan 2.2 (3s–8s @ 480p, 5 ratios) and LTX-2.3 (2s–4s @ 512p/720p/1024p Upscaled with native audio) ZeroGPU jobs with MP4 downloads.",
    badge: "Live · Video Studio",
    live: true,
  },
  {
    icon: Image,
    title: "Text-to-Image & AI Editing",
    description:
      "Generate crisp stills in 7 aspect ratios via FLUX.1 schnell & FLUX.2 klein on Cloudflare Workers AI and apply AI image-to-image edits.",
    badge: "Live · Image Studio",
    live: true,
  },
  {
    icon: Globe,
    title: "Multilingual Prompt Understanding",
    description:
      "Write naturally in English, Hindi, Hinglish, Marathi, Arabic, Spanish, Japanese, and more with action-preserving translation & motion enhancement.",
    badge: "Live · 19+ Languages",
    live: true,
  },
  {
    icon: Cloud,
    title: "Automatic Private Cloud Saving",
    description:
      "Every completed asset is saved automatically to private Supabase Storage with signed download URLs and default project linking.",
    badge: "Live · Private Cloud",
    live: true,
  },
  {
    icon: ShieldCheck,
    title: "Atomic Credits & Exact Refunds",
    description:
      "Backend-verified credit reservations, idempotency keys, and guaranteed automatic refunds when a GPU job fails or times out.",
    badge: "Live · Credit Engine",
    live: true,
  },
  {
    icon: Layers,
    title: "Projects & Scene Builder",
    description:
      "Organize generated clips into projects, reorder sequences, and preview combined timelines without deleting shared media (Clip Trim coming soon).",
    badge: "Live · Trim Soon",
    live: true,
  },
];

const HOW_IT_WORKS = [
  {
    step: "01",
    title: "Sign In & Initialize Free Wallets",
    description:
      "Authenticate securely with Google OAuth to receive 20 video credits and 20 image credits on your personal 24-hour reset cycle.",
  },
  {
    step: "02",
    title: "Describe Your Scene in Any Language",
    description:
      "Enter prompts in English, Hindi, Hinglish, or other supported languages. Prompts pass automated safety moderation before execution.",
  },
  {
    step: "03",
    title: "Track Real Queue & GPU Statuses",
    description:
      "Watch honest job milestones — Preparing prompt, Waiting in queue, Generating, Saving, Completed, or Failed — without fake progress bars.",
  },
  {
    step: "04",
    title: "Preview, Download & Organize",
    description:
      "Completed outputs auto-save to private cloud storage under your selected project, ready for signed preview and download across devices.",
  },
];

const FAQS = [
  {
    question: "Is NovaVideo AI genuinely free to run?",
    answer:
      "Yes. Every layer is architected exclusively on zero-cost tiers (Vercel Hobby for personal/portfolio frontend, Render Free for FastAPI, Supabase Free for Postgres/Auth/Storage, Cloudflare Workers AI free daily Neurons, and Hugging Face ZeroGPU free daily quota).",
  },
  {
    question: "How does the 24-hour daily credit cycle work?",
    answer:
      "Each user receives 20 video credits and 20 image credits in separate wallets. Your personal 24-hour reset cycle starts on first signup and never resets early simply by logging out and back in.",
  },
  {
    question: "What happens if a generation job fails or times out?",
    answer:
      "Credits are reserved atomically on the backend when a job starts and refunded automatically and exactly once (guarded by idempotency keys) if the job fails, times out, or hits provider quota limits.",
  },
  {
    question: "Why can free video queues take up to 2 minutes or more?",
    answer:
      "Free Hugging Face ZeroGPU Spaces share serverless GPUs across public demand and enforce daily GPU time caps. NovaVideo AI tracks real provider queue states honestly and never simulates fake instant results.",
  },
  {
    question: "How are my prompts and generated files stored?",
    answer:
      "Completed outputs are saved automatically in private Supabase Storage buckets accessed via short-lived signed URLs, subject to per-user free-tier storage caps (50 MB) with full delete control.",
  },
];

const PIPELINE_STEPS = [
  "Preparing prompt",
  "Waiting in queue",
  "Generating",
  "Saving",
  "Completed",
];

export function LandingPage() {
  const [openFaq, setOpenFaq] = useState<number | null>(0);
  const { session, isSupabaseConfigured, signInWithGoogle } = useAuth();

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      {/* Top Navigation */}
      <header className="sticky top-0 z-40 border-b border-zinc-800/80 bg-zinc-950/85 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Link to="/" className="transition hover:opacity-90">
            <BrandMark />
          </Link>

          <nav className="hidden items-center gap-7 text-sm text-zinc-400 md:flex">
            <a href="#features" className="transition hover:text-zinc-100">
              Features
            </a>
            <a href="#how-it-works" className="transition hover:text-zinc-100">
              How It Works
            </a>
            <a href="#credits" className="transition hover:text-zinc-100">
              Daily Credits
            </a>
            <a href="#faq" className="transition hover:text-zinc-100">
              FAQ
            </a>
          </nav>

          <div className="flex items-center gap-2.5">
            <Link
              to="/app/settings"
              className="hidden rounded-xl border border-zinc-800 bg-zinc-900/80 px-3.5 py-2 text-xs font-medium text-zinc-300 transition hover:bg-zinc-800 hover:text-zinc-100 sm:inline-flex"
            >
              System Status
            </Link>
            <Link
              to={session ? "/app/dashboard" : "/login"}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-500 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-indigo-400 sm:text-sm"
            >
              <span>{session ? "Open Dashboard" : "Get Started"}</span>
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
        </div>
      </header>

      {/* Hero Section */}
      <section className="relative overflow-hidden border-b border-zinc-800/80">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 -top-40 h-96 bg-gradient-to-b from-indigo-500/12 via-zinc-900/20 to-transparent blur-3xl"
        />
        <div className="relative mx-auto grid max-w-6xl gap-10 px-4 py-16 sm:px-6 sm:py-24 lg:grid-cols-12 lg:items-center">
          <div className="lg:col-span-7">
            <div className="inline-flex items-center gap-2 rounded-full border border-zinc-800 bg-zinc-900/80 px-3 py-1 text-xs text-zinc-300">
              <Sparkles className="h-3.5 w-3.5 text-indigo-400" />
              <span>Zero-Cost AI Video &amp; Image SaaS Platform</span>
            </div>

            <h1 className="mt-5 text-4xl font-semibold tracking-tight text-zinc-50 sm:text-5xl lg:text-6xl">
              Create Stunning AI Videos &amp; Images
            </h1>

            <p className="mt-5 max-w-xl text-base leading-relaxed text-zinc-400 sm:text-lg">
              A production-architected workspace with multilingual prompt intelligence, atomic
              daily credits, persistent background job queues, and private cloud storage — built
              entirely on verified free infrastructure.
            </p>

            <div className="mt-8 flex flex-wrap items-center gap-3">
              <Link
                to={session ? "/app/dashboard" : "/login"}
                className="inline-flex items-center gap-2 rounded-xl bg-indigo-500 px-5 py-3 text-sm font-semibold text-white transition hover:bg-indigo-400"
              >
                <span>{session ? "Go to Dashboard" : "Get Started"}</span>
                <ArrowRight className="h-4 w-4" />
              </Link>
              <Link
                to="/app/video-studio"
                className="inline-flex items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-900 px-5 py-3 text-sm font-medium text-zinc-200 transition hover:bg-zinc-800"
              >
                <Video className="h-4 w-4 text-indigo-400" />
                <span>Explore Studios</span>
              </Link>
              {!session && (
                <button
                  type="button"
                  disabled={!isSupabaseConfigured}
                  onClick={() => void signInWithGoogle("/app/dashboard")}
                  className="inline-flex items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-950/90 px-4 py-3 text-xs font-medium text-zinc-200 transition hover:bg-zinc-900 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <LogIn className="h-3.5 w-3.5 text-indigo-400" />
                  <span>
                    {isSupabaseConfigured
                      ? "Sign in with Google"
                      : "Google Sign-In (Configure .env)"}
                  </span>
                </button>
              )}
            </div>

            <div className="mt-8 flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-zinc-400">
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                20 Video + 20 Image credits every 24h
              </span>
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                No fake outputs or hidden billing
              </span>
            </div>
          </div>

          {/* Honest Architecture Preview Card (No Fake Renders) */}
          <div className="lg:col-span-5">
            <SurfaceCard className="p-6">
              <div className="flex items-center justify-between border-b border-zinc-800/80 pb-4">
                <div className="flex items-center gap-2 text-sm font-medium text-zinc-100">
                  <Film className="h-4 w-4 text-indigo-400" />
                  <span>Studio Pipeline Preview</span>
                </div>
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                  Live Free Tier
                </span>
              </div>

              <div className="mt-5 space-y-4">
                <div className="rounded-xl border border-zinc-800 bg-zinc-950/80 p-4">
                  <p className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                    Multilingual Prompt Input Example
                  </p>
                  <p className="mt-2 text-sm text-zinc-300">
                    &ldquo;Ek futuristic city dikhao jahan raat me neon lights ho aur camera dheere
                    dheere buildings ke beech move kare.&rdquo;
                  </p>
                </div>

                <div className="rounded-xl border border-zinc-800 bg-zinc-950/80 p-4">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-zinc-300">Real Queue Milestones</span>
                    <span className="text-zinc-500">Zero fake %</span>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {PIPELINE_STEPS.map((status, idx) => (
                      <span
                        key={status}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1 text-xs text-zinc-400"
                      >
                        <span className="text-[10px] font-mono text-zinc-500">{idx + 1}</span>
                        {status}
                      </span>
                    ))}
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div className="rounded-xl border border-zinc-800 bg-zinc-950/80 p-3.5">
                    <span className="text-zinc-500">Image AI</span>
                    <p className="mt-1 font-medium text-zinc-200">Cloudflare Workers AI</p>
                  </div>
                  <div className="rounded-xl border border-zinc-800 bg-zinc-950/80 p-3.5">
                    <span className="text-zinc-500">Video AI</span>
                    <p className="mt-1 font-medium text-zinc-200">HF ZeroGPU (Wan + LTX)</p>
                  </div>
                </div>
              </div>
            </SurfaceCard>
          </div>
        </div>
      </section>

      {/* Feature Showcase */}
      <section id="features" className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
        <div className="max-w-2xl">
          <p className="text-xs font-medium uppercase tracking-wider text-indigo-400">
            Feature Showcase
          </p>
          <h2 className="mt-2 text-2xl font-semibold tracking-tight text-zinc-50 sm:text-3xl">
            Engineered like a production SaaS, running on $0 infrastructure
          </h2>
          <p className="mt-3 text-sm text-zinc-400">
            Every workflow is designed with explicit reliability boundaries, private asset storage,
            and transparent phase rollout.
          </p>
        </div>

        <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((feature) => {
            const Icon = feature.icon;
            return (
              <SurfaceCard key={feature.title} className="flex flex-col justify-between p-6">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-zinc-800 bg-zinc-950 text-indigo-400">
                      <Icon className="h-5 w-5" />
                    </span>
                    {feature.live ? (
                      <span className="inline-flex items-center rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                        {feature.badge}
                      </span>
                    ) : (
                      <ComingSoonBadge label={feature.badge} />
                    )}
                  </div>
                  <h3 className="mt-4 text-base font-semibold text-zinc-100">{feature.title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-zinc-400">
                    {feature.description}
                  </p>
                </div>
              </SurfaceCard>
            );
          })}
        </div>
      </section>

      {/* How It Works */}
      <section id="how-it-works" className="border-y border-zinc-800/80 bg-zinc-900/25">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
          <div className="max-w-2xl">
            <p className="text-xs font-medium uppercase tracking-wider text-indigo-400">
              How It Works
            </p>
            <h2 className="mt-2 text-2xl font-semibold tracking-tight text-zinc-50 sm:text-3xl">
              From prompt to private cloud storage in four auditable steps
            </h2>
          </div>

          <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {HOW_IT_WORKS.map((item) => (
              <SurfaceCard key={item.step} className="p-6">
                <span className="font-mono text-xs font-semibold text-indigo-400">
                  STEP {item.step}
                </span>
                <h3 className="mt-3 text-base font-semibold text-zinc-100">{item.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-zinc-400">{item.description}</p>
              </SurfaceCard>
            ))}
          </div>
        </div>
      </section>

      {/* Daily Credits */}
      <section id="credits" className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
        <div className="grid gap-8 lg:grid-cols-12 lg:items-start">
          <div className="lg:col-span-5">
            <p className="text-xs font-medium uppercase tracking-wider text-indigo-400">
              Daily Credits
            </p>
            <h2 className="mt-2 text-2xl font-semibold tracking-tight text-zinc-50 sm:text-3xl">
              Predictable 24-hour free wallets
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-zinc-400">
              Your personal 24-hour cycle begins at signup. Credits are calculated strictly on the
              backend, reserved atomically per job, and refunded in full if generation fails.
            </p>
            <div className="mt-6 flex items-center gap-2 text-xs text-zinc-400">
              <Clock className="h-4 w-4 text-indigo-400" />
              <span>Subject to verified free-tier daily GPU and Neuron caps.</span>
            </div>
          </div>

          <div className="grid gap-5 sm:grid-cols-2 lg:col-span-7">
            <SurfaceCard className="p-6">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-zinc-100">Video Wallet</span>
                <Coins className="h-4 w-4 text-indigo-400" />
              </div>
              <p className="mt-3 text-3xl font-semibold tracking-tight text-zinc-50">
                20 <span className="text-sm font-normal text-zinc-400">credits / 24h</span>
              </p>
              <ul className="mt-4 space-y-2 border-t border-zinc-800/80 pt-4 text-xs text-zinc-400">
                <li className="flex justify-between">
                  <span>Wan 2.2 Silent (3s / 4s / 6s / 8s @ 480p)</span>
                  <span className="text-zinc-200">8 / 10 / 15 / 20 credits</span>
                </li>
                <li className="flex justify-between">
                  <span>LTX-2.3 Audio (2s / 3s / 4s @ 512p)</span>
                  <span className="text-zinc-200">8 / 12 / 15 credits</span>
                </li>
                <li className="flex justify-between">
                  <span>LTX-2.3 Audio (720p / 1024p Upscaled)</span>
                  <span className="text-zinc-200">12–20 credits</span>
                </li>
              </ul>
              <p className="mt-3 text-[11px] text-zinc-500">
                All video jobs share the 300s/day ZeroGPU pool; options match connected Space capabilities.
              </p>
            </SurfaceCard>

            <SurfaceCard className="p-6">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-zinc-100">Image Wallet</span>
                <Coins className="h-4 w-4 text-indigo-400" />
              </div>
              <p className="mt-3 text-3xl font-semibold tracking-tight text-zinc-50">
                20 <span className="text-sm font-normal text-zinc-400">credits / 24h</span>
              </p>
              <ul className="mt-4 space-y-2 border-t border-zinc-800/80 pt-4 text-xs text-zinc-400">
                <li className="flex justify-between">
                  <span>Standard generation (7 aspect ratios)</span>
                  <span className="text-zinc-200">5 credits</span>
                </li>
                <li className="flex justify-between">
                  <span>High-quality generation (1:1, 8 steps)</span>
                  <span className="text-zinc-200">10 credits</span>
                </li>
                <li className="flex justify-between">
                  <span>Image-to-Image AI editing (7 ratios)</span>
                  <span className="text-zinc-200">5 credits</span>
                </li>
              </ul>
              <p className="mt-3 text-[11px] text-zinc-500">
                Separate from the video wallet; backed by Cloudflare Workers AI (10,000 Neurons/day).
              </p>
            </SurfaceCard>
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section id="faq" className="border-t border-zinc-800/80 bg-zinc-900/20">
        <div className="mx-auto max-w-4xl px-4 py-16 sm:px-6 sm:py-20">
          <div className="text-center">
            <p className="text-xs font-medium uppercase tracking-wider text-indigo-400">FAQ</p>
            <h2 className="mt-2 text-2xl font-semibold tracking-tight text-zinc-50 sm:text-3xl">
              Frequently Asked Questions
            </h2>
          </div>

          <div className="mt-10 space-y-3">
            {FAQS.map((faq, idx) => {
              const isOpen = openFaq === idx;
              return (
                <SurfaceCard key={faq.question} className="overflow-hidden">
                  <button
                    type="button"
                    onClick={() => setOpenFaq(isOpen ? null : idx)}
                    aria-expanded={isOpen}
                    className="flex w-full items-center justify-between gap-4 px-6 py-4 text-left text-sm font-medium text-zinc-100 transition hover:bg-zinc-900/80"
                  >
                    <span>{faq.question}</span>
                    {isOpen ? (
                      <ChevronUp className="h-4 w-4 shrink-0 text-zinc-400" />
                    ) : (
                      <ChevronDown className="h-4 w-4 shrink-0 text-zinc-400" />
                    )}
                  </button>
                  {isOpen && (
                    <div className="border-t border-zinc-800/80 px-6 py-4 text-sm leading-relaxed text-zinc-400">
                      {faq.answer}
                    </div>
                  )}
                </SurfaceCard>
              );
            })}
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-zinc-800/80 bg-zinc-950">
        <div className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-10 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <div>
            <BrandMark />
            <p className="mt-2 text-xs text-zinc-500">
              Zero-cost AI video and image generation portfolio platform.
            </p>
          </div>
          <div className="flex flex-wrap gap-5 text-xs text-zinc-400">
            <Link to="/app/dashboard" className="hover:text-zinc-100">
              Dashboard
            </Link>
            <Link to="/app/video-studio" className="hover:text-zinc-100">
              Video Studio
            </Link>
            <Link to="/app/image-studio" className="hover:text-zinc-100">
              Image Studio
            </Link>
            <Link to="/app/help" className="hover:text-zinc-100">
              Help Center
            </Link>
            <Link to="/app/settings" className="hover:text-zinc-100">
              Settings
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
