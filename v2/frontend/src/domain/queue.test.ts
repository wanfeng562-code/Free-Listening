import { describe, expect, it } from 'vitest';
import { Queue } from './queue';
import { lyricIndex, parseLrc } from './lyrics';
import type { Media } from '../types';
import { reorderVisible } from './playlist';

const media = (id: string): Media => ({ id, title: id, favorite: false, kind: 'audio', artist: '', album: '', uploader: '', duration_ms: 1000, cover_url: '', description: '', lyrics: '', lyric_offset_ms: 0, sources: [] });
describe('shared local/online queue', () => {
  it('moving another row preserves the playing entry identity', () => {
    const q = new Queue(); q.replace([media('local'), media('online'), media('third')], 1);
    const current = q.current.id; q.move(0, 2);
    expect(q.current.id).toBe(current); expect(q.index).toBe(0);
  });
  it('removing a row before the current entry does not restart another track', () => {
    const q = new Queue(); q.replace([media('a'), media('b')], 1);
    expect(q.remove(q.items[0].id)).toBe(false); expect(q.current.media.id).toBe('b');
  });
  it('natural single repeat and manual next have different semantics', () => {
    const q = new Queue(); q.replace([media('a'), media('b')]); q.mode = 'single';
    expect(q.next(true)?.media.id).toBe('a'); expect(q.next(false)?.media.id).toBe('b');
  });
  it('sequential playback stops at the end and loop wraps', () => {
    const q = new Queue(); q.replace([media('a'), media('b')], 1); q.mode = 'sequential';
    expect(q.next(true)).toBeUndefined(); q.mode = 'loop'; expect(q.next(true)?.media.id).toBe('a');
  });
  it('shuffle plays the remaining tracks once before replenishing its bag', () => {
    const q = new Queue(); q.replace([media('a'), media('b'), media('c'), media('d')]); q.mode = 'shuffle';
    const ids = [q.next()!.media.id, q.next()!.media.id, q.next()!.media.id];
    expect(new Set(ids).size).toBe(3); expect(ids).not.toContain('a');
    const previous = q.previous(); expect(previous?.media.id).toBe(ids[1]);
    expect(q.next()?.media.id).toBe(ids[2]);
  });
  it('duplicate media entries remain individually removable', () => {
    const q = new Queue(); q.replace([media('a'), media('a')]); expect(q.items[0].id).not.toBe(q.items[1].id);
    q.remove(q.items[0].id); expect(q.items.length).toBe(1);
  });
  it('restores individual queue references and random history after restart', () => {
    const q = new Queue(); q.replace([media('a'), media('b'), media('c')]); q.mode = 'shuffle';
    const first = q.current.id; q.next(); const playing = q.current.id;
    const restored = new Queue(); restored.restore(JSON.parse(JSON.stringify(q.snapshot())));
    expect(restored.current.id).toBe(playing); expect(restored.mode).toBe('shuffle');
    expect(restored.previous()?.id).toBe(first);
  });
  it('ignores broken recovery data rather than making the queue unusable', () => {
    const q = new Queue(); q.restore({ version: 1, items: [null] });
    expect(q.current).toBeUndefined(); q.replace([media('a')]); expect(q.current.media.id).toBe('a');
  });
  it.each(['loop', 'single', 'sequential', 'shuffle'] as const)('next-up has priority in %s mode', mode => {
    const q = new Queue(); q.replace([media('a'), media('b'), media('c')]); q.mode = mode;
    q.insertNext(media('deliberately queued')); expect(q.next(true)?.media.id).toBe('deliberately queued');
  });
});
describe('LRC timestamps and offsets', () => {
  it('supports repeated timestamps, fractions and file-level offset', () => {
    const lines = parseLrc('[offset:-100]\n[00:10.50][00:20.00]hello\n[00:01.00]intro');
    expect(lines.map(l => l.time)).toEqual([900, 10400, 19900]); expect(lyricIndex(lines, 10500)).toBe(1);
  });
  it('handles blank lyrics and a user adjustment before the first line', () => {
    expect(parseLrc('[ar:artist]')).toEqual([]); expect(lyricIndex([{ time: 1000, text: 'line' }], 1000, 500)).toBe(-1);
  });
});

it('Web reordering preserves invisible local playlist entries', () => {
  expect(reorderVisible(['local-a', 'online-a', 'local-b', 'online-b'], ['online-a', 'online-b'], 0, 1)).toEqual(['local-a', 'online-b', 'local-b', 'online-a']);
});
