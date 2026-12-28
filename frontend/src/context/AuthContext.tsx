import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import type { Session } from "@supabase/supabase-js";
import { fetchAuthMe, syncAuthUser, type AuthUserStateResponse } from "../lib/api";
import { isSupabaseConfigured, supabase } from "../lib/supabase";

interface AuthContextValue {
  session: Session | null;
  userState: AuthUserStateResponse | null;
  loading: boolean;
  syncing: boolean;
  authError: string | null;
  isSupabaseConfigured: boolean;
  signInWithGoogle: (redirectToPath?: string) => Promise<void>;
  signOut: () => Promise<void>;
  refreshUserState: () => Promise<void>;
  clearAuthError: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);
const OAUTH_REDIRECT_STORAGE_KEY = "novavideo_oauth_redirect";

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [userState, setUserState] = useState<AuthUserStateResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(isSupabaseConfigured);
  const [syncing, setSyncing] = useState<boolean>(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const lastSyncedTokenRef = useRef<string | null>(null);

  const runBackendSync = useCallback(async (activeSession: Session) => {
    const token = activeSession.access_token;
    if (!token || lastSyncedTokenRef.current === token) {
      return;
    }

    lastSyncedTokenRef.current = token;
    setSyncing(true);
    setAuthError(null);
    try {
      const synced = await syncAuthUser(token);
      setUserState({
        profile: synced.profile,
        roles: synced.roles,
        wallets: synced.wallets,
        default_project: synced.default_project,
      });
    } catch (err) {
      lastSyncedTokenRef.current = null;
      setAuthError(
        err instanceof Error ? err.message : "Failed to synchronize profile with backend.",
      );
    } finally {
      setSyncing(false);
    }
  }, []);

  useEffect(() => {
    if (!supabase) {
      setLoading(false);
      return;
    }

    let isMounted = true;

    supabase.auth
      .getSession()
      .then(({ data, error }) => {
        if (!isMounted) return;
        if (error) {
          setAuthError(error.message);
          setLoading(false);
          return;
        }
        setSession(data.session);
        setLoading(false);
        if (data.session) {
          void runBackendSync(data.session);
        }
      })
      .catch((err: unknown) => {
        if (!isMounted) return;
        setAuthError(err instanceof Error ? err.message : "Failed to check authentication session.");
        setLoading(false);
      });

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      if (!isMounted) return;
      setSession(nextSession);
      setLoading(false);
      if (nextSession) {
        void runBackendSync(nextSession);
      } else {
        lastSyncedTokenRef.current = null;
        setUserState(null);
      }
    });

    return () => {
      isMounted = false;
      subscription.unsubscribe();
    };
  }, [runBackendSync]);

  const signInWithGoogle = useCallback(async (redirectToPath?: string) => {
    if (!supabase) {
      setAuthError(
        "Supabase Auth is not configured yet. Add VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY to frontend/.env.",
      );
      return;
    }

    setAuthError(null);
    if (redirectToPath && redirectToPath.startsWith("/")) {
      window.sessionStorage.setItem(OAUTH_REDIRECT_STORAGE_KEY, redirectToPath);
    }

    const { error } = await supabase.auth.signInWithOAuth({
      provider: "google",
      options: {
        redirectTo: `${window.location.origin}/auth/callback`,
        queryParams: {
          access_type: "offline",
          prompt: "select_account",
        },
      },
    });

    if (error) {
      setAuthError(error.message);
    }
  }, []);

  const signOut = useCallback(async () => {
    setAuthError(null);
    lastSyncedTokenRef.current = null;
    if (supabase) {
      const { error } = await supabase.auth.signOut();
      if (error) {
        setAuthError(error.message);
      }
    }
    setSession(null);
    setUserState(null);
  }, []);

  const refreshUserState = useCallback(async () => {
    if (!session?.access_token) return;
    setSyncing(true);
    setAuthError(null);
    try {
      const fresh = await fetchAuthMe(session.access_token);
      setUserState(fresh);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Failed to load profile from backend.");
    } finally {
      setSyncing(false);
    }
  }, [session?.access_token]);

  const clearAuthError = useCallback(() => {
    setAuthError(null);
  }, []);

  return (
    <AuthContext.Provider
      value={{
        session,
        userState,
        loading,
        syncing,
        authError,
        isSupabaseConfigured,
        signInWithGoogle,
        signOut,
        refreshUserState,
        clearAuthError,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}

export function consumePostAuthRedirect(fallback = "/app/dashboard"): string {
  const stored = window.sessionStorage.getItem(OAUTH_REDIRECT_STORAGE_KEY);
  window.sessionStorage.removeItem(OAUTH_REDIRECT_STORAGE_KEY);
  if (stored && stored.startsWith("/")) {
    return stored;
  }
  return fallback;
}
