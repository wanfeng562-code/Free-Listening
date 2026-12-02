import type { Media } from '../types';

export type PlayMode = 'sequential' | 'loop' | 'single' | 'shuffle';
export interface QueueItem { id: string; media: Media; mode: 'audio' | 'video' }
export interface QueueSnapshot { version: 1; items: QueueItem[]; index: number; mode: PlayMode; history: string[]; bag: string[]; future?: string[]; priority?: string[] }
export class Queue {
  items: QueueItem[] = [];
  index = -1;
  mode: PlayMode = 'loop';
  private history: string[] = [];
  private bag: string[] = [];
  private future: string[] = [];
  private priority: string[] = [];
  get current() { return this.items[this.index]; }
  snapshot(): QueueSnapshot { return { version: 1, items: this.items, index: this.index, mode: this.mode, history: this.history, bag: this.bag, future: this.future, priority: this.priority }; }
  restore(value: unknown) {
    if (!value || typeof value !== 'object') return;
    const data = value as Partial<QueueSnapshot>;
    if (data.version !== 1 || !Array.isArray(data.items) || !data.items.every(item => item && typeof item.id === 'string' && ['audio', 'video'].includes(item.mode) && item.media && typeof item.media.id === 'string' && typeof item.media.title === 'string' && Array.isArray(item.media.sources))) return;
    // Restore stable entry IDs and shuffle history; never start playback during restoration.
    if (new Set(data.items.map(item => item.id)).size !== data.items.length) return;
    this.items = data.items;
    this.index = this.items.length ? Math.max(0, Math.min(Number.isInteger(data.index) ? data.index! : 0, this.items.length - 1)) : -1;
    this.mode = ['sequential', 'loop', 'single', 'shuffle'].includes(data.mode || '') ? data.mode! : 'loop';
    const valid = new Set(this.items.map(item => item.id));
    this.history = Array.isArray(data.history) ? data.history.filter(id => valid.has(id)) : [];
    this.bag = Array.isArray(data.bag) ? [...new Set(data.bag.filter(id => valid.has(id)))] : [];
    this.future = Array.isArray(data.future) ? data.future.filter(id => valid.has(id)) : [];
    this.priority = Array.isArray(data.priority) ? data.priority.filter(id => valid.has(id)) : [];
  }
  replace(media: Media[], start = 0, mode: 'audio' | 'video' = 'audio') {
    this.items = media.map(m => ({ id: crypto.randomUUID(), media: m, mode }));
    this.index = this.items.length ? Math.max(0, Math.min(start, this.items.length - 1)) : -1;
    this.history = []; this.bag = []; this.future = []; this.priority = [];
  }
  insertNext(media: Media, mode: 'audio' | 'video' = 'audio') {
    const item = { id: crypto.randomUUID(), media, mode };
    this.items.splice(this.index + 1, 0, item);
    this.future = [];
    if (this.index < 0) this.index = 0;
    else this.priority.unshift(item.id);
  }
  jump(index: number) {
    if (!this.items[index]) return;
    if (this.current && index !== this.index) this.history.push(this.current.id);
    this.index = index; this.future = []; this.bag = this.bag.filter(id => id !== this.current.id);
    this.priority = this.priority.filter(id => id !== this.current.id);
  }
  next(natural = false): QueueItem | undefined {
    if (!this.items.length) return;
    const previous = this.current?.id;
    const prioritized = this.priority.shift();
    if (prioritized) { this.index = this.items.findIndex(i => i.id === prioritized); this.bag = this.bag.filter(id => id !== prioritized); this.future = []; }
    else if (natural && this.mode === 'single') return this.current;
    else if (this.mode === 'shuffle' && this.future.length) { const following = this.future.pop(); this.index = this.items.findIndex(i => i.id === following); }
    else if (this.mode === 'shuffle') {
      if (!this.bag.length) {
        this.bag = this.items.filter(i => i.id !== previous).map(i => i.id);
        for (let i = this.bag.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [this.bag[i], this.bag[j]] = [this.bag[j], this.bag[i]]; }
      }
      const next = this.bag.pop();
      this.index = next ? this.items.findIndex(i => i.id === next) : 0;
    } else if (this.index + 1 < this.items.length) this.index++;
    else if (this.mode === 'loop') this.index = 0;
    else return;
    if (previous) this.history.push(previous);
    return this.current;
  }
  previous() {
    const id = this.history.pop();
    if (this.mode === 'shuffle') {
      if (!id) return this.current;
      if (this.current) this.future.push(this.current.id);
    }
    const index = id ? this.items.findIndex(i => i.id === id) : -1;
    this.index = index >= 0 ? index : this.index > 0 ? this.index - 1 : this.mode === 'loop' ? this.items.length - 1 : 0;
    return this.current;
  }
  remove(id: string) {
    const current = this.current?.id;
    const index = this.items.findIndex(i => i.id === id);
    if (index < 0) return false;
    this.items.splice(index, 1); this.bag = this.bag.filter(i => i !== id);
    this.history = this.history.filter(i => i !== id); this.future = this.future.filter(i => i !== id); this.priority = this.priority.filter(i => i !== id);
    this.index = current === id ? Math.min(index, this.items.length - 1) : this.items.findIndex(i => i.id === current);
    return current === id;
  }
  move(from: number, to: number) {
    if (from < 0 || from >= this.items.length || to < 0 || to >= this.items.length) return;
    const current = this.current?.id;
    this.items.splice(to, 0, this.items.splice(from, 1)[0]);
    this.index = this.items.findIndex(i => i.id === current);
  }
}
