import { useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { api, onSession, refreshSession, setSession } from "./api";
import { useTheme } from "./theme";
import type { Me, TokenOut } from "./types";

type Status = "loading" | "signed-in" | "signed-out";

interface AuthState {
  status: Status;
  user: Me | null;
  login: (email: string, password: string) => Promise<Me>;
  register: (body: { full_name: string; email: string; password: string; handle?: string }) => Promise<Me>;
  logout: () => Promise<void>;
  /** After a profile change, or a password change that issued new tokens. */
  updateUser: (user: Me) => void;
  acceptSession: (session: TokenOut) => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [user, setUser] = useState<Me | null>(null);
  const queryClient = useQueryClient();
  const { setTheme } = useTheme();

  useEffect(
    () =>
      onSession((session) => {
        setUser(session?.user ?? null);
        setStatus(session ? "signed-in" : "signed-out");
        if (!session) queryClient.clear(); // nothing of one user's data survives sign-out
      }),
    [queryClient],
  );

  // A returning visitor still has a refresh cookie: trade it for a session. The refresh
  // cookie itself is unreadable here, so a separate hint cookie says whether to try.
  useEffect(() => {
    if (document.cookie.split("; ").includes("ps_has_session=1")) void refreshSession();
    else setSession(null);
  }, []);

  const acceptSession = useCallback(
    (session: TokenOut) => {
      queryClient.clear();
      setSession(session);
      setTheme(session.user.theme);
    },
    [queryClient, setTheme],
  );

  const login = useCallback(
    async (email: string, password: string) => {
      const session = await api<TokenOut>("/api/v1/auth/login", {
        method: "POST",
        body: { email, password },
      });
      acceptSession(session);
      return session.user;
    },
    [acceptSession],
  );

  const register = useCallback<AuthState["register"]>(
    async (body) => {
      const session = await api<TokenOut>("/api/v1/auth/register", { method: "POST", body });
      acceptSession(session);
      return session.user;
    },
    [acceptSession],
  );

  const logout = useCallback(async () => {
    try {
      await api("/api/v1/auth/logout", { method: "POST" });
    } finally {
      setSession(null);
    }
  }, []);

  return (
    <AuthContext.Provider
      value={{ status, user, login, register, logout, updateUser: setUser, acceptSession }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth outside AuthProvider");
  return value;
}

/** The signed-in user. Only for pages behind <RequireAuth>. */
export function useMe(): Me {
  const { user } = useAuth();
  if (!user) throw new Error("useMe needs a signed-in user");
  return user;
}
