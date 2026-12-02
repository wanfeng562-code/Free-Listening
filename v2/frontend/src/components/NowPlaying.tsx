import { useEffect, useMemo, useRef, useState } from 'react';
import { Expand, ListMusic, Maximize2, Pin, RefreshCw, Subtitles } from 'lucide-react';
import { api, isDesktop } from '../api';
import { lyricIndex, parseLrc } from '../domain/lyrics';
import { Cover } from './MediaList';
import type { Media, Playback, PlayerSnapshot } from '../types';

export function NowPlaying({ media, mode, snapshot, descriptor, quality, onQuality, seek, track, reload, occluded = false }: { media?: Media; mode?: string; snapshot: PlayerSnapshot; descriptor: Playback | null; quality: string; onQuality: (value: string) => void; seek: (ms: number) => unknown; track: (type: string, id: number | string) => unknown; reload: () => unknown; occluded?: boolean }) {
  const [lyrics, setLyrics] = useState({ text: '', offset_ms: 0 });
  const anchor = useRef<HTMLDivElement>(null);
  useEffect(() => { let disposed = false; setLyrics({ text: '', offset_ms: 0 }); if (media) void api<{ text: string; offset_ms: number }>(`/media/${media.id}/lyrics`).then(value => { if (!disposed) setLyrics(value); }).catch(() => {}); return () => { disposed = true; }; }, [media?.id]);
  const lines = useMemo(() => parseLrc(lyrics.text), [lyrics.text]);
  const index = lyricIndex(lines, snapshot.position_ms, lyrics.offset_ms);
  useEffect(() => { document.querySelector('.lyric-line.active')?.scrollIntoView({ behavior: 'smooth', block: 'center' }); }, [index]);

  useEffect(() => {
    if (!isDesktop() || mode !== 'video' || !anchor.current) return;
    let disposed = false;
    const update = async () => {
      if (disposed || !anchor.current) return;
      const rect = anchor.current.getBoundingClientRect();
      const viewport = anchor.current.closest('main')?.getBoundingClientRect();
      const hidden = occluded || !rect.width || !rect.height || (viewport && (rect.top < viewport.top || rect.bottom > viewport.bottom));
      const { invoke } = await import('@tauri-apps/api/core');
      await invoke('video_bounds', { x: rect.x, y: rect.y, width: hidden ? 0 : rect.width, height: hidden ? 0 : rect.height, scale: window.devicePixelRatio }).catch(() => {});
    };
    const observer = new ResizeObserver(() => { void update(); }); observer.observe(anchor.current);
    window.addEventListener('resize', update); window.addEventListener('scroll', update, true); void update();
    return () => { disposed = true; observer.disconnect(); window.removeEventListener('resize', update); window.removeEventListener('scroll', update, true); void import('@tauri-apps/api/core').then(({ invoke }) => invoke('video_bounds', { x: 0, y: 0, width: 0, height: 0, scale: 1 })); };
  }, [mode, occluded]);

  if (!media) return <div className="empty-state"><ListMusic size={48} /><h2>让喜欢的作品开始播放</h2><p>从搜索、收藏或歌单选择一首，音乐会一直陪着你。</p></div>;
  const fullscreen = async () => {
    if (isDesktop()) { const { getCurrentWindow } = await import('@tauri-apps/api/window'); const win = getCurrentWindow(); await win.setFullscreen(!await win.isFullscreen()); }
    else if (!document.fullscreenElement) await document.documentElement.requestFullscreen(); else await document.exitFullscreen();
  };
  const pin = async () => { const { getCurrentWindow } = await import('@tauri-apps/api/window'); const win = getCurrentWindow(); await win.setAlwaysOnTop(!await win.isAlwaysOnTop()); };
  return <section className={'now-playing ' + (mode === 'video' ? 'video-playing' : '')}>
    <div className="now-toolbar"><span className="eyebrow">NOW PLAYING</span><div className="inline-actions">{mode !== 'video' && media.sources.some(source => source.kind === 'bilibili') && <label>音质 <select aria-label="音质" value={quality} onChange={e => onQuality(e.target.value)}><option value="best">最佳兼容</option><option value="high">高音质</option><option value="medium">标准</option><option value="low">节省流量</option></select></label>}<button title="重新加载" onClick={() => reload()}><RefreshCw size={18} /></button>{isDesktop() && <button title="置顶窗口" onClick={() => void pin()}><Pin size={18} /></button>}<button title="全屏" onClick={() => void fullscreen()}><Maximize2 size={18} /></button></div></div>
    {mode === 'video' ? <><div ref={anchor} className="video-host" data-testid="video-host"><div className="video-placeholder"><Expand size={40} /><span>{snapshot.state === 'loading' ? '正在解析视频…' : '原生视频画面'}</span></div></div><div className="video-tools">
      <label>清晰度 <select value={quality} onChange={e => onQuality(e.target.value)}><option value="best">最佳可用</option><option value="1080p">1080P</option><option value="720p">720P</option><option value="480p">480P</option></select></label>
      <button onClick={async () => { const { open } = await import('@tauri-apps/plugin-dialog'); const path = await open({ filters: [{ name: '字幕', extensions: ['srt', 'ass', 'vtt', 'ssa'] }] }); if (path) { const { invoke } = await import('@tauri-apps/api/core'); await invoke('player_command', { command: 'subtitle-file', value: path }); } }}><Subtitles size={16} /> 加载字幕</button>
      {snapshot.tracks?.some(t => t.type === 'audio') && <select aria-label="音轨" value={snapshot.tracks.find(t => t.type === 'audio' && t.selected)?.id ?? 'auto'} onChange={e => track('audio', e.target.value === 'auto' ? 'auto' : Number(e.target.value))}><option value="auto">自动音轨</option>{snapshot.tracks.filter(t => t.type === 'audio').map(t => <option key={t.id} value={t.id}>{t.title || t.lang || `音轨 ${t.id}`}</option>)}</select>}
      {snapshot.tracks?.some(t => t.type === 'sub') && <select aria-label="字幕轨道" value={snapshot.tracks.find(t => t.type === 'sub' && t.selected)?.id ?? 'no'} onChange={e => track('sub', e.target.value === 'no' ? 'no' : Number(e.target.value))}><option value="no">关闭字幕</option>{snapshot.tracks.filter(t => t.type === 'sub').map(t => <option key={t.id} value={t.id}>{t.title || t.lang || `字幕 ${t.id}`}</option>)}</select>}
      {descriptor?.chapters.length ? <select aria-label="章节" value="" onChange={e => seek(Number(e.target.value))}><option value="">跳转章节</option>{descriptor.chapters.map(c => <option key={c.start_ms} value={c.start_ms}>{c.title}</option>)}</select> : null}
    </div><h2>{media.title}</h2><p className="muted">{media.uploader || media.artist}</p></> : <div className="audio-scene"><div className="album-scene"><Cover media={media} /><h1>{media.title}</h1><p>{media.artist || media.uploader}</p><span className="source-label">{media.album || '属于你的音乐时刻'}</span></div><div className="lyrics-scene">{lines.length ? <div className="lyrics-scroll">{lines.map((line, i) => <button className={'lyric-line ' + (i === index ? 'active' : '')} key={`${line.time}-${i}`} onClick={() => seek(line.time + lyrics.offset_ms)}>{line.text || '♪'}</button>)}</div> : lyrics.text ? <div className="lyrics-scroll">{lyrics.text.split('\n').map((text, index) => <p className="lyric-line" key={index}>{text}</p>)}</div> : <div className="no-lyrics"><span>♪</span><h3>此刻，专心听</h3><p>暂无歌词，可在作品信息中添加 LRC 歌词。</p></div>}</div></div>}
  </section>;
}
