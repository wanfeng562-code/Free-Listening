// Storage is a recovery aid. Corrupt JSON, privacy restrictions or a full quota must not stop playback.
export function readStored<T>(key: string, fallback: T): T {
  try {
    const value = localStorage.getItem(key);
    if (!value) return fallback;
    const parsed = JSON.parse(value);
    return parsed !== null && typeof parsed === typeof fallback && Array.isArray(parsed) === Array.isArray(fallback) ? parsed as T : fallback;
  }
  catch { return fallback; }
}

export function writeStored(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* The active in-memory player remains usable. */ }
}
