import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api, clearTokens, getAccessToken, getRefreshToken, storeTokens } from '@/api/client';
import type { TokenResponse, UserMe } from '@/types';

interface AuthContextValue {
  user: UserMe | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<UserMe>;
  demoLogin: (role: string) => Promise<UserMe>;
  register: (payload: {
    email: string;
    password: string;
    full_name: string;
    phone?: string;
    mine_id?: string;
    department_id?: string;
  }) => Promise<UserMe>;
  logout: () => Promise<void>;
  refreshProfile: () => Promise<void>;
  hasPermission: (perm: string) => boolean;
  hasRole: (role: string) => boolean;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserMe | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  const refreshProfile = useCallback(async () => {
    const token = getAccessToken();
    if (!token) {
      setUser(null);
      setLoading(false);
      return;
    }
    try {
      const res = await api.get<UserMe>('/auth/me');
      setUser(res.data);
    } catch {
      clearTokens();
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshProfile();
  }, [refreshProfile]);

  const login = async (email: string, password: string): Promise<UserMe> => {
    const res = await api.post<TokenResponse>('/auth/login', { email, password });
    storeTokens(res.data.access_token, res.data.refresh_token);
    setUser(res.data.user);
    return res.data.user;
  };

  const demoLogin = async (role: string): Promise<UserMe> => {
    const res = await api.post<TokenResponse>('/auth/demo-login', { role });
    storeTokens(res.data.access_token, res.data.refresh_token);
    setUser(res.data.user);
    return res.data.user;
  };

  const register = async (payload: {
    email: string;
    password: string;
    full_name: string;
    phone?: string;
    mine_id?: string;
    department_id?: string;
  }): Promise<UserMe> => {
    const res = await api.post<TokenResponse>('/auth/register', payload);
    storeTokens(res.data.access_token, res.data.refresh_token);
    setUser(res.data.user);
    return res.data.user;
  };

  const logout = async () => {
    try {
      const refresh_token = getRefreshToken();
      if (getAccessToken()) {
        await api.post('/auth/logout', { refresh_token });
      }
    } finally {
      clearTokens();
      setUser(null);
    }
  };

  const hasPermission = useCallback(
    (perm: string) => {
      if (!user) return false;
      if (user.roles.includes('super_admin')) return true;
      return user.permissions.includes(perm);
    },
    [user]
  );

  const hasRole = useCallback(
    (role: string) => {
      if (!user) return false;
      return user.roles.includes(role);
    },
    [user]
  );

  return (
    <AuthContext.Provider value={{ user, loading, login, demoLogin, register, logout, refreshProfile, hasPermission, hasRole }}>
      {children}
    </AuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
