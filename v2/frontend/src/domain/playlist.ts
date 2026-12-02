import type { Media, Playlist } from '../types';

export interface PlaylistTrack {
  entryId: string;
  media: Media;
}

export interface PlaylistTracksResponse {
  playlist: Playlist;
  items: Media[];
}

/** /tracks omits deleted media. Resolve each occurrence against the full playlist before filtering. */
export function playlistRows({ playlist, items }: PlaylistTracksResponse): PlaylistTrack[] {
  const mediaById = new Map(items.map(media => [media.id, media]));
  const rows: PlaylistTrack[] = [];
  for (const [index, mediaId] of playlist.items.entries()) {
    const media = mediaById.get(mediaId);
    if (media && !media.deleted) rows.push({ entryId: playlist.entry_ids[index], media });
  }
  return rows;
}

/** Encode an order or a removal without losing the media reference of any surviving occurrence. */
export function playlistOrder(playlist: Playlist, entryIds: string[]) {
  const mediaByEntry = new Map(playlist.entry_ids.map((id, index) => [id, playlist.items[index]]));
  const items = entryIds.map(id => {
    const mediaId = mediaByEntry.get(id);
    if (!mediaId) throw new Error('歌单条目已变化，请刷新后重试');
    return mediaId;
  });
  return { items, entry_ids: entryIds };
}

/** The two lists contain stable entry IDs. Invisible entries keep their exact slots. */
export function reorderVisible(original: string[], visible: string[], from: number, to: number): string[] {
  if (from < 0 || from >= visible.length || to < 0 || to >= visible.length) return original;
  const ids = [...visible]; ids.splice(to, 0, ids.splice(from, 1)[0]);
  const eligible = new Set(visible); let index = 0;
  return original.map(id => eligible.has(id) ? ids[index++] : id);
}
