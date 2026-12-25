import type {
  DownloadsResponse,
  MediaItem,
  NotificationItem,
  ReleaseCandidate,
  SearchResponse,
  TitleDetails,
  TrendingArtist,
  Capabilities,
} from '../types/media';

export interface TelegramWebApp {
  initData?: string;
  initDataUnsafe?: {
    start_param?: string;
  };
  colorScheme?: 'dark' | 'light';
  ready?: () => void;
  expand?: () => void;
  openLink?: (url: string, options?: { try_instant_view?: boolean }) => void;
}

declare global {
  interface Window {
    Telegram?: {
      WebApp?: TelegramWebApp;
    };
  }
}

const TOKEN_KEY = 'mp_bearer_token';
const API_BASE = '/mediaapp/api';

export function captureTokenFromURL(): void {
  try {
    const params = new URLSearchParams(window.location.search);
    const tok = params.get('token');
    if (tok) {
      window.sessionStorage.setItem(TOKEN_KEY, tok);
      params.delete('token');
      const rest = params.toString();
      window.history.replaceState({}, '', `${window.location.pathname}${rest ? `?${rest}` : ''}${window.location.hash}`);
    }
  } catch {
    // Ignore storage errors in restricted webviews
  }
}

function authHeaders(): Record<string, string> {
  const headers: Record<string, string> = {};
  const initData = window.Telegram?.WebApp?.initData;
  if (initData) {
    headers['X-Telegram-Init-Data'] = initData;
  }
  try {
    const tok = window.sessionStorage.getItem(TOKEN_KEY);
    if (tok) {
      headers['Authorization'] = `Bearer ${tok}`;
    }
  } catch {
    // Ignore
  }
  return headers;
}

async function apiJSON<T>(path: string, init?: RequestInit): Promise<T> {
  const timeoutMs = path.includes('/releases') || path.includes('/torrserver/add') ? 60_000 : 25_000;
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: init?.signal ?? controller.signal,
      headers: {
        ...authHeaders(),
        ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
        ...(init?.headers ?? {}),
      },
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new Error('Превышено время ожидания ответа от сервера');
    }
    throw err;
  } finally {
    window.clearTimeout(timer);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = (data && typeof data.error === 'string' && data.error) || `HTTP ${res.status}`;
    throw new Error(msg);
  }
  return data as T;
}

export function openExternalURL(url: string): void {
  if (!url) return;
  const tgOpen = window.Telegram?.WebApp?.openLink;
  if (tgOpen) {
    tgOpen(url);
    return;
  }
  window.open(url, '_blank', 'noopener,noreferrer');
}

export const fetchMe = () =>
  apiJSON<{ ok: boolean; user: { id: number; first_name: string }; capabilities: Capabilities }>('/me');

export const fetchDiscover = (kind: 'trending' | 'movies' | 'tv' | 'music', page = 1) =>
  apiJSON<{ ok: boolean; kind: string; page: number; total_pages: number; items: MediaItem[] | TrendingArtist[] }>(
    `/discover?kind=${encodeURIComponent(kind)}&page=${page}`,
  );

export const searchMedia = (q: string, scope: 'all' | 'movie' | 'tv' | 'music' | 'free') =>
  apiJSON<SearchResponse>(`/search?q=${encodeURIComponent(q)}&scope=${encodeURIComponent(scope)}`);

export const fetchTitleDetails = (mediaType: 'movie' | 'tv', tmdbId: number) =>
  apiJSON<TitleDetails>(`/title/${mediaType}/${tmdbId}`);

export const fetchTitleReleases = (mediaType: 'movie' | 'tv', tmdbId: number, season?: number) =>
  apiJSON<{ ok: boolean; source: string; arr_id?: number | null; releases: ReleaseCandidate[] }>(
    `/title/${mediaType}/${tmdbId}/releases${season ? `?season=${season}` : ''}`,
  );

export const createSeerrRequest = (payload: {
  media_type: 'movie' | 'tv';
  tmdb_id: number;
  title: string;
  seasons?: number[];
  profile_id?: number;
}) =>
  apiJSON<{ ok: boolean; request_id?: number; status?: number }>('/request', {
    method: 'POST',
    body: JSON.stringify(payload),
  });

export const grabRelease = (releaseToken: string) =>
  apiJSON<{ ok: boolean; message: string }>('/grab', {
    method: 'POST',
    body: JSON.stringify({ release_token: releaseToken }),
  });

export const addToTorrServer = (payload: { release_token: string; title: string; poster?: string }) =>
  apiJSON<{ ok: boolean; hash: string; title: string; metadata_ready: boolean; stream_url?: string | null; emby_synced: boolean }>(
    '/torrserver/add',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  );

export const addMusic = (payload: { kind: 'artist' | 'slskd'; token: string }) =>
  apiJSON<{ ok: boolean; message: string }>('/music/add', {
    method: 'POST',
    body: JSON.stringify(payload),
  });

export const fetchDownloads = () => apiJSON<DownloadsResponse>('/downloads');

export const runDownloadAction = (action: string, hash?: string) =>
  apiJSON<{ ok: boolean }>('/downloads/action', {
    method: 'POST',
    body: JSON.stringify({ action, hash }),
  });

export const fetchNotifications = (kind = 'all', limit = 50) =>
  apiJSON<{ ok: boolean; items: NotificationItem[] }>(
    `/notifications?kind=${encodeURIComponent(kind)}&limit=${limit}`,
  );
