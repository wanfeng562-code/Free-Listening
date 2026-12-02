import type { components } from './generated/api';
export type Source = Required<components['schemas']['Source']>;
export interface Media extends Omit<Required<components['schemas']['MediaInput']>, 'sources'> {
  sources: Source[]; revision?: number; deleted?: boolean; updated_at?: string;
  availability?: { local_available: boolean; missing: boolean; archived?: boolean };
}
export interface Playlist extends Omit<Required<components['schemas']['PlaylistInput']>, 'base_revision'> { revision?: number }
export interface Playback { id: string; request_id: string; duration_ms: number; streams: { kind: 'video' | 'audio'; url: string }[]; chapters: { title: string; start_ms: number }[]; formats: { id: string; height?: number; abr?: number; ext: string }[] }
export type PlayerState = 'idle' | 'loading' | 'playing' | 'paused' | 'buffering' | 'ended' | 'error';
export interface PlayerSnapshot { state: PlayerState; position_ms: number; duration_ms: number; volume: number; rate: number; error?: string; tracks?: { id: number; type: string; title?: string; lang?: string; selected?: boolean }[] }
export interface PlayerPort {
  load(source: Playback, mode: 'audio' | 'video', position?: number): Promise<void>;
  play(): Promise<void>; pause(): Promise<void>; seek(ms: number): Promise<void>;
  volume(value: number): Promise<void>; rate(value: number): Promise<void>;
  selectTrack(type: string, id: number | string): Promise<void>;
  subscribe(listener: (state: PlayerSnapshot) => void): () => void;
  dispose(): Promise<void>;
}
export interface Job { id: string; state: string; progress: number; phase: string; error: string; payload: { kind: string; url: string; input_path: string }; result: Record<string, unknown> }
export interface Bootstrap { mode: 'desktop' | 'web'; authenticated: boolean; capabilities: Record<string, boolean>; version: string }
export interface SyncStatus { state: string; last_success?: number; error?: string; pending: number; configuration: { url?: string; enabled?: boolean } }
export interface Statistics { total_seconds: number; total_plays: number; unique_media: number; top: { id: string; title: string; seconds: number; count: number }[]; recent: { id: string; title: string; seconds_played: number; position_ms: number; media_id: string }[] }
