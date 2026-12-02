import { Disc3, Download, Heart, MoreHorizontal, Play, Plus, Video } from 'lucide-react';
import type { Media } from '../types';
import { formatTime } from '../domain/lyrics';

export function Cover({ media, className = '' }: { media?: Media; className?: string }) {
  const hue = (media?.title || '自由听').split('').reduce((n, s) => n + s.charCodeAt(0), 0) % 360;
  return <div className={'cover ' + className} style={{ background: `linear-gradient(145deg,hsl(${hue} 28% 70%),hsl(${hue + 40} 28% 33%))` }}>
    {media?.cover_url ? <img src={media.cover_url} alt="" referrerPolicy="no-referrer" loading="lazy" onError={e => { e.currentTarget.style.display = 'none'; }} /> : <Disc3 size={40} strokeWidth={1.2} />}
  </div>;
}

interface Props {
  items: Media[]; saved: Set<string>; desktop: boolean; grid?: boolean;
  play: (index: number, video?: boolean) => void; save: (media: Media) => void;
  enqueue: (media: Media) => void; menu: (media: Media, entryId?: string) => void; download: (media: Media) => void;
  selected?: Set<string>; toggleSelect?: (id: string) => void;
  entryIds?: string[];
  reorder?: (from: string, to: string) => void;
}
const entryDragType = 'application/x-freelisten-playlist-entry';

export function MediaList({ items, saved, desktop, grid, play, save, enqueue, menu, download, selected, toggleSelect, entryIds, reorder }: Props) {
  if (grid) return <div className="media-grid">{items.map((media, index) => <article className="media-card" key={`${media.id}:${index}`}>
    <div className="card-art"><Cover media={media} /><span className="duration-pill">{formatTime(media.duration_ms)}</span><button className="card-play" aria-label={`播放 ${media.title}`} onClick={() => play(index)}><Play fill="currentColor" size={22} /></button></div>
    <h3 title={media.title}>{media.title}</h3><p>{media.artist || media.uploader || '未知艺术家'}</p>
    <div className="card-actions"><button title={(saved.has(media.id) || media.favorite) ? '取消收藏' : '收藏'} className={(saved.has(media.id) || media.favorite) ? 'liked' : ''} onClick={() => save(media)}><Heart size={16} fill={(saved.has(media.id) || media.favorite) ? 'currentColor' : 'none'} /></button>
      <button title="下一首播放" onClick={() => enqueue(media)}><Plus size={17} /></button>
      {desktop && <button title="播放视频" onClick={() => play(index, true)}><Video size={17} /></button>}
      {desktop && <button title="下载" onClick={() => download(media)}><Download size={16} /></button>}
      <button title="更多操作" onClick={() => menu(media)}><MoreHorizontal size={19} /></button></div>
  </article>)}</div>;
  return <div className="track-table"><div className="track-heading"><span>#</span><span>标题</span><span>艺术家 / UP 主</span><span>来源</span><span>时长</span><span /></div>{items.map((media, index) => {
    const entryId = entryIds?.[index];
    return <div className="track-row" key={entryId || `${media.id}:${index}`} onDoubleClick={() => play(index)}
      draggable={Boolean(entryId && reorder)}
      onDragStart={e => { if (entryId) e.dataTransfer.setData(entryDragType, entryId); }}
      onDragOver={e => { if (reorder && e.dataTransfer.types.includes(entryDragType)) e.preventDefault(); }}
      onDrop={e => {
        const source = e.dataTransfer.getData(entryDragType);
        if (entryId && source && reorder) { e.preventDefault(); reorder(source, entryId); }
      }}>
    {selected ? <input type="checkbox" aria-label={`选择 ${media.title}`} checked={selected.has(media.id)} onChange={() => toggleSelect?.(media.id)} /> : <button className="track-number" aria-label={`播放 ${media.title}`} onClick={() => play(index)}><span>{String(index + 1).padStart(2, '0')}</span><Play size={15} /></button>}
    <div className="track-title"><Cover media={media} /><div><strong>{media.title}</strong><small>{media.album || (media.kind === 'video' ? desktop ? '视频作品' : 'B 站音频' : '音乐作品')}{media.availability?.missing ? ' · 文件待定位' : ''}</small></div></div>
    <span className="muted truncate">{media.artist || media.uploader || '未知艺术家'}</span>
    <span className="source-label">{media.availability?.local_available ? '本地' : media.availability?.archived ? '网盘' : media.sources.some(s => s.kind === 'bilibili') ? 'BILIBILI' : '本地'}</span>
    <span className="muted time">{formatTime(media.duration_ms)}</span>
    <div className="row-actions">{desktop && media.kind === 'video' && <button title="播放视频" aria-label={`${media.title} 播放视频`} onDoubleClick={e => e.stopPropagation()} onClick={() => play(index, true)}><Video size={16} /></button>}<button title="下一首播放" onClick={() => enqueue(media)}><Plus size={16} /></button><button aria-label={`${media.title} 更多操作`} onClick={() => menu(media, entryId)}><MoreHorizontal size={20} /></button></div>
  </div>; })}</div>;
}
