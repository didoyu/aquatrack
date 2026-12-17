import axios, { create, isAxiosError, isCancel, AxiosError, InternalAxiosRequestConfig } from 'axios';
import { checkConnection, useConnection } from '@/store/connection';
import { useSessionStore } from '@/store/session';

export const api = create({ timeout: 15_000, headers: { Accept: 'application/json' }, maxRedirects: 0 });

type RetryConfig = InternalAxiosRequestConfig & { _retried?: boolean; generation?: number };

function active(config: RetryConfig) {
  const state = useConnection.getState();
  return config.generation === state.generation && config.baseURL === state.address + '/api';
}

api.interceptors.request.use((config: RetryConfig) => {
  const state = useConnection.getState();
  if (state.status !== 'connected' || (config._retried && !active(config))
      || !/^\/(?!\/)/.test(config.url ?? '') || config.url?.includes('\\')) {
    throw new Error('Invalid or inactive AquaTrack connection.');
  }
  config.generation = state.generation;
  config.baseURL = state.address + '/api';
  config.headers.delete('Authorization');
  const { accessToken } = useSessionStore.getState();
  if (accessToken) config.headers.Authorization = 'Bearer ' + accessToken;
  return config;
});

let refreshing: { generation: number; token: string; task: Promise<void> } | undefined;

async function refresh(config: RetryConfig, token: string) {
  const response = await axios.post(config.baseURL + '/auth/refresh/', { refresh: token },
    { timeout: 15_000, maxRedirects: 0 });
  const session = useSessionStore.getState();
  if (!active(config) || token !== session.refreshToken) throw new Error('Session changed.');
  await session.updateTokens(response.data.access, response.data.refresh);
}

api.interceptors.response.use(response => {
  if (!active(response.config)) throw new Error('Connection changed.');
  return response;
}, async (error: AxiosError) => {
  const original = error.config as RetryConfig | undefined;
  if (!original || !active(original)) throw error;
  if (!error.response && !isCancel(error)) checkConnection();
  const token = useSessionStore.getState().refreshToken;
  const skipRefresh = ['/auth/login/', '/auth/register/', '/auth/refresh/'].some((path) => original.url?.includes(path));
  if (error.response?.status !== 401 || original._retried || !token || skipRefresh) throw error;

  original._retried = true;
  if (!refreshing || refreshing.generation !== original.generation || refreshing.token !== token) {
    refreshing = { generation: original.generation!, token, task: refresh(original, token) };
  }
  const pending = refreshing;
  try {
    await pending.task;
  } catch (failure) {
    if (active(original) && isAxiosError(failure)) {
      if (!failure.response) checkConnection();
      else if ([400, 401, 403].includes(failure.response.status) && token === useSessionStore.getState().refreshToken)
        await useSessionStore.getState().clearSession();
    }
    throw failure;
  } finally {
    if (refreshing === pending) refreshing = undefined;
  }
  return api(original);
});

function extractApiError(data: unknown): string | null {
  if (typeof data === 'string' && data.trim()) return data.trim();
  if (Array.isArray(data)) {
    const messages = data.map(extractApiError).filter((item): item is string => Boolean(item));
    return messages.length ? messages.join(' ') : null;
  }
  if (data && typeof data === 'object') {
    const record = data as Record<string, unknown>;
    if (typeof record.detail === 'string' && record.detail.trim()) return record.detail.trim();
    const parts: string[] = [];
    for (const [field, value] of Object.entries(record)) {
      const message = extractApiError(value);
      if (!message) continue;
      if (field === 'non_field_errors' || field === 'detail') {
        parts.push(message);
      } else {
        const label = field.replace(/_/g, ' ').replace(/^\w/, (char) => char.toUpperCase());
        parts.push(`${label}: ${message}`);
      }
    }
    return parts.length ? parts.join(' ') : null;
  }
  return null;
}

export function errorMessage(error: unknown) {
  if (isAxiosError(error)) {
    if (!error.response) return 'Cannot reach AquaTrack. Check your Wi-Fi and API address.';
    const message = extractApiError(error.response.data);
    if (message) return message;
  }
  return 'Something went wrong. Please try again.';
}
