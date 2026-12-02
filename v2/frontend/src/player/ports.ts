import type { Playback, PlayerPort, PlayerSnapshot } from '../types';
import { isDesktop, streamUrl } from '../api';

export class BrowserPlayer implements PlayerPort {
  readonly audio = new Audio();
  private listeners = new Set<(state: PlayerSnapshot) => void>();
  private state: PlayerSnapshot = { state: 'idle', position_ms: 0, duration_ms: 0, volume: 80, rate: 1 };
  private generation = 0;
  private onMetadata?: () => void;
  constructor() {
    this.audio.preload = 'metadata';
    this.audio.volume = 0.8;
    const update = () => this.emit({ position_ms: this.audio.currentTime * 1000, duration_ms: Number.isFinite(this.audio.duration) ? this.audio.duration * 1000 : 0 });
    this.audio.addEventListener('timeupdate', update);
    this.audio.addEventListener('durationchange', update);
    this.audio.addEventListener('playing', () => this.emit({ state: 'playing', error: undefined }));
    this.audio.addEventListener('pause', () => { if (!this.audio.ended) this.emit({ state: 'paused' }); });
    this.audio.addEventListener('waiting', () => this.emit({ state: 'buffering' }));
    this.audio.addEventListener('ended', () => this.emit({ state: 'ended' }));
    this.audio.addEventListener('error', () => this.emit({ state: 'error', error: '播放中断，请重新加载或选择兼容音质' }));
  }
  private emit(update: Partial<PlayerSnapshot>) { this.state = { ...this.state, ...update }; this.listeners.forEach(fn => fn(this.state)); }
  async load(source: Playback, _mode: 'audio' | 'video', position = 0) {
    const generation = ++this.generation;
    const stream = source.streams.find(s => s.kind === 'audio') || source.streams[0];
    if (this.onMetadata) this.audio.removeEventListener('loadedmetadata', this.onMetadata);
    this.emit({ state: 'loading', position_ms: position, error: undefined });
    this.audio.src = streamUrl(stream.url);
    this.audio.load();
    this.onMetadata = () => { if (generation === this.generation && position) this.audio.currentTime = Math.min(position / 1000, this.audio.duration || position / 1000); };
    this.audio.addEventListener('loadedmetadata', this.onMetadata, { once: true });
    try { await this.play(); } catch (error) { if (generation === this.generation) throw error; }
  }
  async play() { try { await this.audio.play(); } catch (error) { this.emit({ state: 'paused', error: '请点击播放继续，浏览器需要一次手动操作' }); if (!(error instanceof DOMException && error.name === 'NotAllowedError')) throw error; } }
  async pause() { this.audio.pause(); }
  async seek(ms: number) { this.audio.currentTime = Math.max(0, ms / 1000); }
  async volume(value: number) { this.audio.volume = value / 100; this.emit({ volume: value }); }
  async rate(value: number) { this.audio.playbackRate = value; this.emit({ rate: value }); }
  async selectTrack() { /* Browsers receive a single selected audio stream. */ }
  subscribe(listener: (state: PlayerSnapshot) => void) { this.listeners.add(listener); listener(this.state); return () => { this.listeners.delete(listener); }; }
  async dispose() { this.audio.pause(); this.audio.removeAttribute('src'); this.audio.load(); this.listeners.clear(); }
}

export class NativePlayer implements PlayerPort {
  private loaded = false;
  private listeners = new Set<(state: PlayerSnapshot) => void>();
  private unsubscribe?: () => void;
  private state: PlayerSnapshot = { state: 'idle', position_ms: 0, duration_ms: 0, volume: 80, rate: 1 };
  private async invoke<T>(command: string, args: Record<string, unknown> = {}) { return (await import('@tauri-apps/api/core')).invoke<T>(command, args); }
  async connect() {
    const { listen } = await import('@tauri-apps/api/event');
    this.unsubscribe = await listen<Partial<PlayerSnapshot>>('player-state', event => {
      this.state = { ...this.state, ...event.payload }; this.listeners.forEach(fn => fn(this.state));
    });
  }
  async load(source: Playback, mode: 'audio' | 'video', position = 0) { await this.invoke('player_load', { source, mode, position }); this.loaded = true; await this.volume(this.state.volume); await this.rate(this.state.rate); }
  async play() { await this.invoke('player_command', { command: 'play', value: null }); }
  async pause() { await this.invoke('player_command', { command: 'pause', value: null }); }
  async seek(ms: number) { await this.invoke('player_command', { command: 'seek', value: ms / 1000 }); }
  async volume(value: number) { this.state = { ...this.state, volume: value }; this.listeners.forEach(fn => fn(this.state)); if (this.loaded) await this.invoke('player_command', { command: 'volume', value }); }
  async rate(value: number) { this.state = { ...this.state, rate: value }; this.listeners.forEach(fn => fn(this.state)); if (this.loaded) await this.invoke('player_command', { command: 'rate', value }); }
  async selectTrack(type: string, id: number | string) { await this.invoke('player_command', { command: type === 'audio' ? 'audio-track' : 'subtitle-track', value: id }); }
  subscribe(listener: (state: PlayerSnapshot) => void) { this.listeners.add(listener); listener(this.state); return () => { this.listeners.delete(listener); }; }
  async dispose() { this.unsubscribe?.(); this.listeners.clear(); await this.invoke('player_command', { command: 'stop', value: null }); }
}

export async function createPlayer(): Promise<PlayerPort> {
  if (isDesktop()) { const port = new NativePlayer(); await port.connect(); return port; }
  return new BrowserPlayer();
}
