import { Link } from "react-router";
import { AlertCircle, Clock, Coins, Flag, Globe, HardDrive, ShieldCheck } from "lucide-react";
import { PageHeader, SurfaceCard } from "../components/ui";

const TOPICS = [
  {
    icon: Coins,
    title: "Daily Credits & Automatic Refunds",
    body: "Each authenticated user receives 20 video credits and 20 image credits in separate wallets every 24 hours starting at signup. Logging out never resets your balance. Failed or timed-out jobs refund the exact reserved amount once.",
  },
  {
    icon: Clock,
    title: "Video Queue & Generation Speed",
    body: "Free Hugging Face ZeroGPU Spaces share public GPU capacity (300 seconds/day free tier). Generation under 2 minutes is a target rather than a guarantee. Real job states update in your history.",
  },
  {
    icon: Globe,
    title: "Multilingual Prompt Understanding",
    body: "NovaVideo AI detects the input language (English, Hindi, Hinglish, Marathi, Gujarati, Bengali, Tamil, Telugu, Kannada, Malayalam, Punjabi, Urdu, Arabic, Spanish, French, German, Japanese, Korean, Chinese, and more), preserves your original prompt, and translates accurately without altering creative actions or camera movement.",
  },
  {
    icon: HardDrive,
    title: "Private Cloud Storage & Limits",
    body: "Completed images and videos save automatically to a private Supabase Storage bucket and load via signed URLs. Free-tier storage caps and file size limits protect the 1 GB bucket limit, and you can delete your media anytime.",
  },
  {
    icon: ShieldCheck,
    title: "Content Safety Policy",
    body: "Prompts and reference uploads are checked before generation to block sexual, violent, harmful, and deceptive content involving real people.",
  },
  {
    icon: AlertCircle,
    title: "Quota Exhaustion Behavior",
    body: "When either the app-wide daily limit or upstream free GPU/Neuron quota is reached, the platform pauses new runs and displays: \"Today's free GPU quota is finished. Please try again later.\"",
  },
];

export function HelpCenterPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Documentation"
        title="Help Center"
        description="Transparent rules for free-tier limits, credit mechanics, multilingual prompts, queue timing, and safety moderation."
        actions={
          <Link
            to="/app/creations"
            className="inline-flex items-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-3.5 py-2 text-xs font-medium text-zinc-100 transition hover:bg-zinc-700"
          >
            <Flag className="h-3.5 w-3.5 text-amber-400" />
            <span>Report Media in My Creations</span>
          </Link>
        }
      />

      <div className="grid gap-4 md:grid-cols-2">
        {TOPICS.map((topic) => {
          const Icon = topic.icon;
          return (
            <SurfaceCard key={topic.title} className="p-6">
              <div className="flex items-center gap-2.5 text-sm font-semibold text-zinc-100">
                <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-zinc-800 bg-zinc-950 text-indigo-400">
                  <Icon className="h-4 w-4" />
                </span>
                <span>{topic.title}</span>
              </div>
              <p className="mt-3 text-sm leading-relaxed text-zinc-400">{topic.body}</p>
            </SurfaceCard>
          );
        })}
      </div>
    </div>
  );
}
