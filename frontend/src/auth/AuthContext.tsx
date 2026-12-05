import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { authApi } from "../api/endpoints";
import { clearSession, getAccessToken, getStoredUser, setSession } from "../api/client";
import type { Profile, User } from "../api/types";

interface AuthState {
  user: User | null;
  profile: Profile | null;
  loading: boolean;
  login: (email: string, password: string, totp?: string) => Promise<User>;
  register: (body: Record<string, unknown>) => Promise<User>;
  logout: () => Promise<void>;
  refreshProfile: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(() => getStoredUser<User>());
  const [profile, setProfile] = useState<Profile | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshProfile = useCallback(async () => {
    if (!getAccessToken()) {
      setProfile(null);
      return;
    }
    try {
      const me = await authApi.me();
      setProfile(me);
      setUser((prev) =>
        prev
          ? { ...prev, role: me.role, full_name: me.full_name, email: me.email }
          : {
              id: me.id,
              email: me.email,
              full_name: me.full_name,
              role: me.role,
              email_verified: true,
            },
      );
    } catch {
      /* keep cached session; a 401 already cleared tokens via client retry */
    }
  }, []);

  useEffect(() => {
    (async () => {
      await refreshProfile();
      setLoading(false);
    })();
  }, [refreshProfile]);

  const login = useCallback(async (email: string, password: string, totp?: string) => {
    const res = await authApi.login(email, password, totp);
    setSession(res.access_token, res.user);
    setUser(res.user);
    await refreshProfile();
    return res.user;
  }, [refreshProfile]);

  const register = useCallback(async (body: Record<string, unknown>) => {
    const res = await authApi.register(body);
    setSession(res.access_token, res.user);
    setUser(res.user);
    await refreshProfile();
    return res.user;
  }, [refreshProfile]);

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } catch {
      /* ignore */
    }
    clearSession();
    setUser(null);
    setProfile(null);
  }, []);

  const value = useMemo(
    () => ({ user, profile, loading, login, register, logout, refreshProfile }),
    [user, profile, loading, login, register, logout, refreshProfile],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

export function homeForRole(role?: string): string {
  switch (role) {
    case "doctor":
      return "/review";
    case "hospital_admin":
      return "/hospital";
    case "platform_admin":
      return "/admin";
    default:
      return "/app";
  }
}
