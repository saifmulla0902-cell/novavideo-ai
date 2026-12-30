import { useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";
import {
  AlertCircle,
  ArrowUpRight,
  Coins,
  Film,
  FolderKanban,
  HelpCircle,
  History,
  Image,
  LayoutDashboard,
  LogIn,
  LogOut,
  Menu,
  Settings,
  Shield,
  User,
  Video,
  X,
  type LucideIcon,
} from "lucide-react";
import { BrandMark, UserAvatar } from "../components/ui";
import { useAuth } from "../context/AuthContext";

interface NavItem {
  label: string;
  to: string;
  icon: LucideIcon;
  soon?: boolean;
  adminOnly?: boolean;
}

const SIDEBAR_ITEMS: NavItem[] = [
  { label: "Dashboard", to: "/app/dashboard", icon: LayoutDashboard },
  { label: "Video Studio", to: "/app/video-studio", icon: Video },
  { label: "Image Studio", to: "/app/image-studio", icon: Image },
  { label: "My Creations", to: "/app/creations", icon: Film },
  { label: "My Projects", to: "/app/projects", icon: FolderKanban },
  { label: "Generation History", to: "/app/history", icon: History },
  { label: "Credits", to: "/app/credits", icon: Coins },
  { label: "Profile", to: "/app/profile", icon: User },
  { label: "Settings", to: "/app/settings", icon: Settings },
  { label: "Help Center", to: "/app/help", icon: HelpCircle },
  { label: "Admin Panel", to: "/app/admin", icon: Shield, adminOnly: true },
];

export function AppLayout() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { session, userState, syncing, authError, signOut, refreshUserState } = useAuth();

  const currentItem =
    SIDEBAR_ITEMS.find((item) => location.pathname.startsWith(item.to)) ?? SIDEBAR_ITEMS[0];

  const handleSignOut = async () => {
    await signOut();
    setMobileOpen(false);
    navigate("/login", { replace: true });
  };

  const renderSessionCard = () => (
    <div className="border-t border-zinc-800/80 p-4">
      <div className="rounded-xl border border-zinc-800/80 bg-zinc-900/70 p-3.5">
        {session ? (
          <>
            <div className="flex items-center gap-2.5">
              <UserAvatar
                size="sm"
                src={userState?.profile.avatar_url}
                name={userState?.profile.full_name}
                email={userState?.profile.email ?? session.user.email}
              />
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-medium text-zinc-100">
                  {userState?.profile.full_name || session.user.email || "Authenticated User"}
                </p>
                <p className="truncate text-[11px] text-zinc-400">
                  {userState?.profile.email ?? session.user.email}
                </p>
              </div>
            </div>
            <div className="mt-3 flex items-center justify-between border-t border-zinc-800 pt-2.5 text-xs text-zinc-400">
              <span>Video / Image</span>
              <span className="font-mono text-zinc-200">
                {syncing
                  ? "..."
                  : userState
                    ? `${userState.wallets.video.balance} / ${userState.wallets.image.balance}`
                    : "— / —"}
              </span>
            </div>
          </>
        ) : (
          <>
            <p className="text-xs font-medium text-zinc-200">Not signed in</p>
            <p className="mt-1 text-[11px] text-zinc-400">
              Sign in with Google to activate your workspace &amp; 24h wallets.
            </p>
            <Link
              to="/login"
              onClick={() => setMobileOpen(false)}
              className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-400"
            >
              <LogIn className="h-3.5 w-3.5" />
              <span>Sign in</span>
            </Link>
          </>
        )}
      </div>
    </div>
  );

  const isAdmin = userState?.roles.includes("admin") ?? false;
  const visibleSidebarItems = SIDEBAR_ITEMS.filter((item) => !item.adminOnly || isAdmin);

  const renderNavLinks = (onNavigate?: () => void) => (
    <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4" aria-label="Workspace navigation">
      {visibleSidebarItems.map((item) => {
        const Icon = item.icon;
        return (
          <NavLink
            key={item.to}
            to={item.to}
            onClick={onNavigate}
            className={({ isActive }) =>
              `group flex items-center justify-between rounded-xl px-3 py-2.5 text-sm font-medium transition ${
                isActive
                  ? "bg-zinc-800/90 text-zinc-50 ring-1 ring-zinc-700/80"
                  : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-100"
              }`
            }
          >
            <span className="flex items-center gap-3">
              <Icon className="h-4 w-4 shrink-0" />
              <span>{item.label}</span>
            </span>
            {item.soon && (
              <span className="rounded-md border border-zinc-800 bg-zinc-950/80 px-1.5 py-0.5 text-[10px] font-normal text-zinc-500">
                Soon
              </span>
            )}
          </NavLink>
        );
      })}
    </nav>
  );

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 lg:flex">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:sticky lg:top-0 lg:flex lg:h-screen lg:w-64 lg:shrink-0 lg:flex-col lg:border-r lg:border-zinc-800/80 lg:bg-zinc-950/95">
        <div className="flex h-16 items-center justify-between border-b border-zinc-800/80 px-5">
          <Link to="/" className="transition hover:opacity-90">
            <BrandMark />
          </Link>
        </div>

        {renderNavLinks()}
        {renderSessionCard()}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div
            className="fixed inset-0 bg-black/70 backdrop-blur-xs"
            onClick={() => setMobileOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative flex h-full w-72 max-w-[85vw] flex-col border-r border-zinc-800 bg-zinc-950">
            <div className="flex h-16 items-center justify-between border-b border-zinc-800 px-5">
              <Link to="/" onClick={() => setMobileOpen(false)}>
                <BrandMark />
              </Link>
              <button
                type="button"
                onClick={() => setMobileOpen(false)}
                aria-label="Close navigation menu"
                className="rounded-lg border border-zinc-800 bg-zinc-900 p-1.5 text-zinc-400 hover:text-zinc-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            {renderNavLinks(() => setMobileOpen(false))}
            {renderSessionCard()}
          </aside>
        </div>
      )}

      {/* Main Content Shell */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-zinc-800/80 bg-zinc-950/85 px-4 backdrop-blur sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
              className="rounded-lg border border-zinc-800 bg-zinc-900 p-2 text-zinc-300 hover:bg-zinc-800 lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="flex items-center gap-2 text-sm">
              <span className="text-zinc-500">Workspace</span>
              <span className="text-zinc-700">/</span>
              <span className="font-medium text-zinc-100">{currentItem.label}</span>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <Link
              to="/"
              className="hidden items-center gap-1 rounded-lg border border-zinc-800 bg-zinc-900/80 px-3 py-1.5 text-xs font-medium text-zinc-300 transition hover:bg-zinc-800 hover:text-zinc-100 sm:inline-flex"
            >
              <span>Landing</span>
              <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>

            {session ? (
              <div className="flex items-center gap-2">
                <Link
                  to="/app/profile"
                  className="hidden items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-900/70 px-2.5 py-1 text-xs text-zinc-200 hover:bg-zinc-800 sm:inline-flex"
                >
                  <UserAvatar
                    size="sm"
                    src={userState?.profile.avatar_url}
                    name={userState?.profile.full_name}
                    email={userState?.profile.email ?? session.user.email}
                  />
                  <span className="max-w-[120px] truncate">
                    {userState?.profile.full_name || session.user.email}
                  </span>
                </Link>
                <button
                  type="button"
                  onClick={() => void handleSignOut()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  <span>Log out</span>
                </button>
              </div>
            ) : (
              <Link
                to="/login"
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-indigo-400"
              >
                <LogIn className="h-3.5 w-3.5" />
                <span>Sign in</span>
              </Link>
            )}
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
          {authError && (
            <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
              <span className="inline-flex items-center gap-2">
                <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
                {authError}
              </span>
              {session && (
                <button
                  type="button"
                  onClick={() => void refreshUserState()}
                  className="rounded-lg border border-rose-400/30 px-2.5 py-1 text-[11px] font-medium hover:bg-rose-500/20"
                >
                  Retry Sync
                </button>
              )}
            </div>
          )}
          <Outlet />
        </main>
      </div>
    </div>
  );
}
