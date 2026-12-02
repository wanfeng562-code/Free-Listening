import { expect, it } from 'vitest';
import type { Media, Playlist } from '../types';
import { playlistOrder, playlistRows, reorderVisible } from './playlist';

it('keeps both occurrences identifiable when a deleted media record is absent from the response', () => {
  const playlist: Playlist = {
    id: 'p', name: 'mixed',
    items: ['gone', 'song', 'other', 'song'],
    entry_ids: ['deleted-entry', 'first', 'unseen', 'second'],
  };
  const song: Media = {
    id: 'song', title: 'song', kind: 'audio', favorite: false, artist: '', album: '', uploader: '',
    duration_ms: 0, cover_url: '', description: '', lyrics: '', lyric_offset_ms: 0, sources: [],
  };
  const rows = playlistRows({ playlist, items: [song, { ...song, id: 'other' }, song] });
  const visible = rows.filter(row => row.media.id === 'song').map(row => row.entryId);
  expect(visible).toEqual(['first', 'second']);
  const moved = playlistOrder(playlist, reorderVisible(playlist.entry_ids, visible, 1, 0));
  expect(moved.entry_ids).toEqual(['deleted-entry', 'second', 'unseen', 'first']);
  expect(moved.items).toEqual(playlist.items);
  expect(playlistOrder(playlist, moved.entry_ids.filter(id => id !== 'first'))).toEqual({
    entry_ids: ['deleted-entry', 'second', 'unseen'], items: ['gone', 'song', 'other'],
  });
});
