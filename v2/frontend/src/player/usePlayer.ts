import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError, mediaInput, send } from '../api';
import { Queue, type PlayMode } from '../domain/queue';
import type { Media, Playback, PlayerPort, PlayerSnapshot } from '../types';
import { createPlayer } from './ports';
import { readStored, writeStored } from './storage';

export function usePlayer(notify: (message: string) => void, authenticated: boolean) {
  const [restored] = useState(() => readStored<{ queue?: unknown; position_ms?: number }>('freelisten.queue', {}));
  const [queue] = useState(() => { const value = new Queue(); value.restore(restored?.queue); return value; });
  const port = useRef<PlayerPort | null>(null);
  const hasLoaded = useRef(false);
  const wantsPlayback = useRef(false);
  const generation = useRef(0);
  const collectionRequest = useRef(0);
  const [version, refresh] = useState(0);
  const [snapshot, setSnapshot] = useState<PlayerSnapshot>({ state: 'idle', position_ms: Math.max(0, Number(restored?.position_ms) || 0), duration_ms: queue.current?.media.duration_ms || 0, volume: 80, rate: 1 });
  const [descriptor, setDescriptor] = useState<Playback | null>(null);
  const [quality, setQuality] = useState('best');
  const [ready, setReady] = useState(false);
  const state = useRef(snapshot); state.current = snapshot;
  const active = useRef<{ id: string; media: Media; started_at: string; seconds: number; since: number; lastCheckpoint: number } | null>(null);
  const advance = useRef<() => void>(() => {});
  const recover = useRef<() => void>(() => {});
  const recovered = useRef(false);
  const ended = useRef(false);
  const canEnd = useRef(false);
  const pendingRecord = useRef(Promise.resolve());

  const persistQueue = useCallback(() => {
    const value = queue.snapshot();
    // Large embedded artwork/lyrics are reloaded from the library rather than duplicated in browser storage.
    writeStored('freelisten.queue', { queue: { ...value, items: value.items.map(item => ({ ...item, media: { ...item.media, lyrics: '', description: '', cover_url: item.media.cover_url?.startsWith('data:') ? '' : item.media.cover_url } })) }, position_ms: state.current.position_ms });
  }, [queue]);
  useEffect(() => { persistQueue(); }, [version, persistQueue]);

  const checkpoint = useCallback(() => {
    persistQueue();
    const current = active.current;
    if (!current) return;
    const timestamp = performance.now();
    if (current.since) { current.seconds += (timestamp - current.since) / 1000; current.since = timestamp; }
    if (current.seconds < 3) return;
    const data = { id: current.id, media_id: current.media.id, title: current.media.title, started_at: current.started_at, seconds_played: current.seconds, position_ms: Math.round(state.current.position_ms) };
    // Durable browser retry queue; recordings are idempotent snapshots keyed by session UUID.
    const key = 'freelisten.pending-plays';
    const backlog = readStored<Record<string, typeof data>>(key, {}); backlog[data.id] = data;
    writeStored(key, backlog);
    pendingRecord.current = pendingRecord.current.then(async () => {
      try {
        await send('/play-records', data);
        const latest = readStored<Record<string, typeof data>>(key, {});
        if (latest[data.id]?.seconds_played <= data.seconds_played) delete latest[data.id];
        writeStored(key, latest);
      } catch { /* Keep the snapshot for reconnect. */ }
    });
  }, [persistQueue]);

  const load = useCallback(async (index: number, position = 0, retry = false) => {
    const item = queue.items[index]; if (!item || !port.current) return;
    if (!retry) { checkpoint(); active.current = null; recovered.current = false; }
    queue.index = index; refresh(v => v + 1); ended.current = false;
    const request = ++generation.current;
    wantsPlayback.current = true;
    hasLoaded.current = false; canEnd.current = false;
    try {
      await port.current.pause();
      if (request !== generation.current) return;
      hasLoaded.current = false;
      setSnapshot(s => ({ ...s, state: 'loading', position_ms: position, error: undefined }));
      try {
        const media = await api<Media>(`/media/${item.media.id}`);
        if (request !== generation.current) return;
        // Queue snapshots omit embedded art and lyrics until a track is selected.
        item.media = media;
      } catch (error) {
        if (!(error instanceof ApiError) || error.code !== 'NOT_FOUND' || item.media.revision !== undefined) throw error;
        await send('/media', mediaInput(item.media));
      }
      if (request !== generation.current) return;
      const data = await send<Playback>('/playback-sessions', { media_id: item.media.id, mode: item.mode, quality, request_id: String(request) });
      if (request !== generation.current || data.request_id !== String(request)) return;
      if (!retry && !position && (item.mode === 'video' || item.media.duration_ms > 900000)) {
        const resume = await api<{ position_ms: number }>(`/media/${item.media.id}/resume`).catch(() => ({ position_ms: 0 }));
        if (resume.position_ms > 5000 && resume.position_ms < item.media.duration_ms - 5000) position = resume.position_ms;
        if (request !== generation.current) return;
      }
      setDescriptor(data);
      if (!retry || !active.current) active.current = { id: crypto.randomUUID(), media: item.media, started_at: new Date().toISOString(), seconds: 0, since: 0, lastCheckpoint: performance.now() };
      await port.current.load(data, item.mode, position);
      if (request !== generation.current) return;
      hasLoaded.current = true;
      if ('mediaSession' in navigator) navigator.mediaSession.metadata = new MediaMetadata({ title: item.media.title, artist: item.media.artist || item.media.uploader, album: item.media.album, artwork: item.media.cover_url ? [{ src: item.media.cover_url }] : [] });
    } catch (error) {
      if (request !== generation.current) return;
      const message = error instanceof Error ? error.message : '播放失败';
      setSnapshot(s => ({ ...s, state: 'error', error: message })); notify(message);
    }
  }, [checkpoint, notify, quality, queue]);

  const next = useCallback((natural = false) => { checkpoint(); const item = queue.next(natural); if (item) void load(queue.index); else { ++generation.current; wantsPlayback.current = false; hasLoaded.current = false; active.current = null; void port.current?.pause(); setSnapshot(s => ({ ...s, state: 'ended' })); } }, [checkpoint, load, queue]);
  advance.current = () => next(true);
  recover.current = () => { if (!recovered.current) { recovered.current = true; void load(queue.index, state.current.position_ms, true); } else notify('播放中断，可点击重新加载或选择其他音质'); };

  useEffect(() => {
    let disposed = false;
    let stop: (() => void) | undefined;
    void createPlayer().then(async player => {
      if (disposed) { await player.dispose(); return; }
      port.current = player;
      setReady(true);
      stop = player.subscribe(update => {
        if (update.state === 'ended' && !canEnd.current) return;
        if (!queue.current) update = { ...update, state: 'idle', position_ms: 0, duration_ms: 0 };
        if (!wantsPlayback.current && ['playing', 'buffering'].includes(update.state)) { void player.pause(); update = { ...update, state: 'paused' }; }
        if (update.state === 'playing') canEnd.current = true;
        if (!hasLoaded.current && update.state === 'idle' && queue.current) update = { ...update, position_ms: state.current.position_ms, duration_ms: queue.current.media.duration_ms };
        const current = active.current;
        if (current?.since) { current.seconds += (performance.now() - current.since) / 1000; current.since = 0; }
        if (current && update.state === 'playing') current.since = performance.now();
        state.current = update; setSnapshot(update);
        if (update.state === 'ended' && !ended.current) { ended.current = true; canEnd.current = false; advance.current(); }
        if (update.state === 'error' && wantsPlayback.current) recover.current();
      });
    }).catch(e => notify(String(e)));
    const timer = setInterval(() => checkpoint(), 10000);
    const flush = () => checkpoint();
    window.addEventListener('pagehide', flush);
    return () => { disposed = true; clearInterval(timer); window.removeEventListener('pagehide', flush); checkpoint(); stop?.(); void port.current?.dispose(); port.current = null; };
  }, [checkpoint, notify, queue]);

  useEffect(() => {
    if (!authenticated) { ++generation.current; wantsPlayback.current = false; checkpoint(); active.current = null; hasLoaded.current = false; void port.current?.pause().catch(() => {}); return; }
    const resend = () => {
      const key = 'freelisten.pending-plays';
      const backlog = readStored<Record<string, { id: string; seconds_played: number }>>(key, {});
      Object.values(backlog).forEach(data => { void send('/play-records', data).then(() => { const latest = readStored<typeof backlog>(key, {}); if (latest[data.id]?.seconds_played <= data.seconds_played) delete latest[data.id]; writeStored(key, latest); }).catch(() => {}); });
    };
    resend(); const timer = setInterval(resend, 30000); window.addEventListener('online', resend);
    return () => { clearInterval(timer); window.removeEventListener('online', resend); };
  }, [authenticated, checkpoint]);

  const play = useCallback((media: Media[], index = 0, mode: 'audio' | 'video' = 'audio') => { queue.replace(media, index, mode); void load(queue.index); }, [load, queue]);
  const playCollection = useCallback(async (fetchItems: () => Promise<Media[]>) => {
    const request = ++collectionRequest.current;
    const playbackAtClick = generation.current;
    const items = await fetchItems();
    if (request !== collectionRequest.current || playbackAtClick !== generation.current) return;
    if (items.length) play(items);
    else notify('当前筛选没有可播放的作品');
  }, [play, notify]);
  const pause = useCallback(async () => {
    ++generation.current; wantsPlayback.current = false; checkpoint();
    state.current = { ...state.current, state: queue.current ? 'paused' : 'idle' }; setSnapshot(state.current);
    await port.current?.pause();
  }, [checkpoint, queue]);
  const resume = useCallback(async () => {
    if (!queue.current) { notify('请先选择一首作品'); return; }
    wantsPlayback.current = true;
    if (!hasLoaded.current || ['idle', 'error', 'ended'].includes(state.current.state)) await load(queue.index, state.current.state === 'ended' ? 0 : state.current.position_ms);
    else await port.current?.play();
  }, [load, queue, notify]);
  const toggle = useCallback(async () => { if (['playing', 'loading', 'buffering'].includes(state.current.state)) await pause(); else await resume(); }, [pause, resume]);
  const previous = useCallback(() => { checkpoint(); queue.previous(); void load(queue.index); }, [checkpoint, load, queue]);
  useEffect(() => {
    if (!('mediaSession' in navigator)) return;
    const handlers: [MediaSessionAction, MediaSessionActionHandler][] = [['play', () => { void resume(); }], ['pause', () => { void pause(); }], ['nexttrack', () => next()], ['previoustrack', previous], ['seekto', info => { void port.current?.seek((info.seekTime || 0) * 1000); }]];
    handlers.forEach(([action, handler]) => { try { navigator.mediaSession.setActionHandler(action, handler); } catch { /* Optional per browser. */ } });
    return () => handlers.forEach(([action]) => { try { navigator.mediaSession.setActionHandler(action, null); } catch {} });
  }, [next, previous, resume, pause]);

  return {
    queue, snapshot, descriptor, version, ready, quality, setQuality, play, playCollection, toggle, pause, resume, next, previous, reload: () => { recovered.current = false; return load(queue.index, snapshot.position_ms, Boolean(active.current)); },
    select: (index: number) => { queue.jump(index); return load(queue.index); }, seek: (ms: number) => port.current?.seek(ms),
    volume: (value: number) => port.current?.volume(value), rate: (value: number) => port.current?.rate(value),
    track: (type: string, id: number | string) => port.current?.selectTrack(type, id),
    mode: (mode: PlayMode) => { queue.mode = mode; refresh(v => v + 1); },
    enqueue: (media: Media, mode: 'audio' | 'video' = 'audio') => { queue.insertNext(media, mode); refresh(v => v + 1); notify('已加入下一首播放'); },
    remove: (id: string) => { const changed = queue.remove(id); refresh(v => v + 1); if (changed) { if (queue.current) void load(queue.index); else { ++generation.current; wantsPlayback.current = false; checkpoint(); active.current = null; hasLoaded.current = false; setDescriptor(null); setSnapshot(s => ({ ...s, state: 'idle', position_ms: 0, duration_ms: 0 })); void port.current?.pause(); } } },
    move: (from: number, to: number) => { queue.move(from, to); refresh(v => v + 1); },
  };
}
