import type { Media, Playlist } from './types';

declare global { interface Window { __TAURI_INTERNALS__?: unknown } }
export const isDesktop = () => Boolean(window.__TAURI_INTERNALS__);
let endpoint = '';
let token = '';

export async function initializeApi() {
  if (isDesktop()) {
    const { invoke } = await import('@tauri-apps/api/core');
    const config = await invoke<{ url: string; token: string }>('bootstrap');
    endpoint = config.url; token = config.token;
  }
}

export class ApiError extends Error {
  constructor(public code: string, message: string, public retryable = false) { super(message); }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(endpoint + '/api/v1' + path, {
    ...init, credentials: 'include', headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}), ...init.headers },
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    if (response.status === 401 && data.code === 'UNAUTHORIZED') window.dispatchEvent(new CustomEvent('auth-expired'));
    throw new ApiError(data.code || 'NETWORK_ERROR', data.message || '请求失败，请稍后重试', data.retryable);
  }
  return response.json();
}

export const send = <T>(path: string, body: unknown, method = 'POST') => api<T>(path, { method, body: JSON.stringify(body) });
export const mediaInput = (m: Media) => Object.fromEntries(Object.entries(m).filter(([key]) => ['id', 'title', 'favorite', 'artist', 'uploader', 'album', 'kind', 'duration_ms', 'cover_url', 'description', 'lyrics', 'lyric_offset_ms', 'sources'].includes(key)));
export const playlistInput = (p: Playlist) => ({ id: p.id, name: p.name, items: p.items, entry_ids: p.entry_ids || [], base_revision: p.revision });

export async function subscribeEvents<T>(onState: (state: T) => void, signal: AbortSignal) {
  while (!signal.aborted) {
    try {
      const response = await fetch(endpoint + '/api/v1/events', { credentials: 'include', headers: token ? { Authorization: 'Bearer ' + token } : {}, signal });
      if (!response.ok || !response.body) throw new Error('Event stream unavailable');
      const reader = response.body.getReader();
      const decoder = new TextDecoder(); let pending = '';
      try {
        while (!signal.aborted) {
          const { done, value } = await reader.read(); if (done) break;
          pending += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
          let end: number;
          while ((end = pending.indexOf('\n\n')) >= 0) {
            const event = pending.slice(0, end); pending = pending.slice(end + 2);
            const data = event.split('\n').filter(line => line.startsWith('data:')).map(line => line.slice(5).trim()).join('\n');
            if (data) onState(JSON.parse(data) as T);
          }
        }
      } finally { await reader.cancel().catch(() => {}); }
    } catch { if (signal.aborted) return; }
    await new Promise<void>(resolve => {
      const finish = () => { clearTimeout(timer); signal.removeEventListener('abort', finish); resolve(); };
      const timer = setTimeout(finish, 3000); signal.addEventListener('abort', finish, { once: true });
      if (signal.aborted) finish();
    });
  }
}

export function streamUrl(url: string) {
  if (isDesktop()) return url;
  const parsed = new URL(url, window.location.origin);
  return parsed.pathname + parsed.search;
}

export function saveFile(name: string, content: string, type = 'application/json') {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = document.createElement('a'); link.href = url; link.download = name; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
