import axios from 'axios';

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(/\/+$/, '');

export function getApiUrl(path: string): string {
  const normalized = path.startsWith('/') ? path : `/${path}`;
  return `${API_BASE}${normalized}`;
}

export function getWebSocketUrl(path: string): string {
  const normalized = path.startsWith('/') ? path : `/${path}`;
  if (API_BASE.startsWith('http://') || API_BASE.startsWith('https://')) {
    const wsBase = API_BASE.replace(/^http/i, 'ws');
    return `${wsBase}${normalized}`;
  }
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${window.location.host}${API_BASE}${normalized}`;
}

export const api = axios.create({
  baseURL: API_BASE,
  headers: {
    'Content-Type': 'application/json',
  },
});

export function getAccessToken(): string | null {
  return localStorage.getItem('mg_access_token');
}

export function getRefreshToken(): string | null {
  return localStorage.getItem('mg_refresh_token');
}

export function storeTokens(accessToken: string, refreshToken: string): void {
  localStorage.setItem('mg_access_token', accessToken);
  localStorage.setItem('mg_refresh_token', refreshToken);
}

export function clearTokens(): void {
  localStorage.removeItem('mg_access_token');
  localStorage.removeItem('mg_refresh_token');
}

api.interceptors.request.use((config) => {
  const token = getAccessToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

let isRefreshing = false;
let pendingQueue: Array<(token: string | null) => void> = [];

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config;
    if (error.response?.status === 401 && !originalRequest._retry) {
      const refresh = getRefreshToken();
      if (
        !refresh ||
        originalRequest.url?.includes('/auth/login') ||
        originalRequest.url?.includes('/auth/demo-login') ||
        originalRequest.url?.includes('/auth/refresh')
      ) {
        clearTokens();
        return Promise.reject(error);
      }

      if (isRefreshing) {
        return new Promise((resolve, reject) => {
          pendingQueue.push((newToken) => {
            if (!newToken) return reject(error);
            originalRequest.headers.Authorization = `Bearer ${newToken}`;
            resolve(api(originalRequest));
          });
        });
      }

      originalRequest._retry = true;
      isRefreshing = true;
      try {
        const res = await axios.post(`${API_BASE}/auth/refresh`, { refresh_token: refresh });
        const { access_token, refresh_token } = res.data;
        storeTokens(access_token, refresh_token);
        pendingQueue.forEach((cb) => cb(access_token));
        pendingQueue = [];
        originalRequest.headers.Authorization = `Bearer ${access_token}`;
        return api(originalRequest);
      } catch (refreshErr) {
        pendingQueue.forEach((cb) => cb(null));
        pendingQueue = [];
        clearTokens();
        return Promise.reject(refreshErr);
      } finally {
        isRefreshing = false;
      }
    }
    return Promise.reject(error);
  }
);

export function extractErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    if (err.code === 'ECONNABORTED' || err.code === 'ETIMEDOUT') {
      return 'Request timed out waiting for the backend server. If the server is waking up or analyzing a large file, retry shortly.';
    }
    if (!err.response) {
      return 'Unable to reach the backend API server. Check your network connection and backend service status.';
    }
    const detail = err.response?.data?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) return detail.map((d) => d.msg || String(d)).join('; ');
    return err.message || 'Request failed';
  }
  return err instanceof Error ? err.message : 'Unexpected error occurred';
}
