import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";

import {
  getCookie,
  getTelegramId,
  login as apiLogin,
  logout as apiLogout,
} from "./api";

type AuthState = {
  ready: boolean;
  isAuthenticated: boolean;
  telegramId: string | null;
};

type AuthContextValue = AuthState & {
  signIn: (telegramId: string, code: string) => Promise<void>;
  signOut: () => Promise<void>;
  refresh: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<AuthState>({
    ready: false,
    isAuthenticated: false,
    telegramId: null,
  });

  const refresh = useCallback(async () => {
    const cookie = await getCookie();
    const tid = await getTelegramId();
    setState({
      ready: true,
      isAuthenticated: !!cookie,
      telegramId: tid,
    });
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const signIn = useCallback(
    async (telegramId: string, code: string) => {
      await apiLogin(telegramId, code);
      await refresh();
    },
    [refresh],
  );

  const signOut = useCallback(async () => {
    await apiLogout();
    await refresh();
  }, [refresh]);

  return (
    <AuthContext.Provider value={{ ...state, signIn, signOut, refresh }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
