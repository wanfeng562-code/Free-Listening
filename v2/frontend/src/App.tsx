import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowDownToLine, ArrowRight, AudioLines, BarChart3, Check, ChevronLeft, ChevronRight, Cloud, Disc3, FolderOpen, Headphones, Heart, Home, Library, ListMusic, LoaderCircle, Moon, MoreHorizontal, Music2, Pause, Play, Plus, Repeat2, Search, Settings2, Shuffle, SkipBack, SkipForward, SlidersHorizontal, Video, Volume2, X } from 'lucide-react';
import { api, initializeApi, isDesktop, mediaInput, playlistInput, saveFile, send, subscribeEvents } from './api';
import { ArchiveControls } from './components/CloudDrives';
import { Dialog } from './components/Dialog';
import { Cover, MediaList } from './components/MediaList';
import { NowPlaying } from './components/NowPlaying';
import { SettingsView, type Preferences } from './components/Settings';
import { BatchEditor } from './components/BatchEditor';
import { playlistOrder, playlistRows, reorderVisible, type PlaylistTrack, type PlaylistTracksResponse } from './domain/playlist';
import { formatTime } from './domain/lyrics';
import type { PlayMode } from './domain/queue';
import { usePlayer } from './player/usePlayer';
import type { Bootstrap, Job, Media, Playlist, Statistics, SyncStatus } from './types';

type Page = 'home' | 'search' | 'library' | 'favorites' | 'playlist' | 'playing' | 'jobs' | 'statistics' | 'settings';
type Modal = { type: 'playlist' | 'media' | 'download' | 'convert' | 'import'; media?: Media; entryId?: string } | null;
const online = (media: Media) => media.sources.some(s => s.kind === 'bilibili');
const fields = ['id', 'title', 'favorite', 'artist', 'uploader', 'album', 'kind', 'duration_ms', 'cover_url', 'description', 'lyrics', 'lyric_offset_ms', 'sources'];
type MediaFilter = 'all' | 'audio' | 'video';
type MediaPage = { items: Media[]; total: number };

function collectionQuery(page: Page, search: string, filter: MediaFilter, desktop: boolean) {
  const params = new URLSearchParams();
  if (page === 'library') params.set('source', 'local');
  else {
    params.set('favorite', 'true');
    if (!desktop) params.set('source', 'bilibili');
  }
  if (page === 'library' || page === 'favorites') {
    if (search) params.set('q', search);
    if (filter !== 'all') params.set('media_kind', filter);
  }
  return params.toString();
}

export default function App() {
  const [bootstrap, setBootstrap] = useState<Bootstrap | null>(null);
  const [page, setPage] = useState<Page>('home');
  const bootstrapMode = useRef('desktop'); bootstrapMode.current = bootstrap?.mode || 'desktop';
  const [query, setQuery] = useState(''); const [localQuery, setLocalQuery] = useState('');
  const [order, setOrder] = useState('totalrank'); const [searchPage, setSearchPage] = useState(1);
  const [results, setResults] = useState<Media[]>([]); const [resultTotal, setResultTotal] = useState(0);
  const [listing, setListing] = useState<MediaPage & { query: string }>({ query: '', items: [], total: 0 });
  const [favoriteTotal, setFavoriteTotal] = useState(0);
  const [filter, setFilter] = useState<MediaFilter>('all');
  const criteria = collectionQuery(page, localQuery, filter, bootstrap?.mode === 'desktop');
  const collectionRef = useRef({ criteria, limit: 100 });
  if (criteria !== collectionRef.current.criteria) collectionRef.current = { criteria, limit: 100 };
  const library = listing.query === criteria ? listing.items : [];
  const total = listing.query === criteria ? listing.total : 0;
  const mediaRequest = useRef(0);
  const lastAppliedRequest = useRef(0);
  const [playlists, setPlaylists] = useState<Playlist[]>([]); const [selectedPlaylist, setSelectedPlaylist] = useState<Playlist | null>(null);
  const [playlistTracks, setPlaylistTracks] = useState<PlaylistTrack[]>([]);
  const playlistRequest = useRef(0);
  const currentPage = useRef<Page>('home'); currentPage.current = page;
  const currentPlaylist = useRef<Playlist | null>(null); currentPlaylist.current = selectedPlaylist;
  const [stats, setStats] = useState<Statistics | null>(null); const [jobs, setJobs] = useState<Job[]>([]);
  const [sync, setSync] = useState<SyncStatus | null>(null); const [toast, setToast] = useState('');
  const [loading, setLoading] = useState(false); const [error, setError] = useState('');
  const [modal, setModal] = useState<Modal>(null); const [queueOpen, setQueueOpen] = useState(false);
  const [bulkMode, setBulkMode] = useState(false); const [selectedIds, setSelectedIds] = useState(new Set<string>()); const [batchOpen, setBatchOpen] = useState(false);
  const [mobilePlaylists, setMobilePlaylists] = useState(false); const [duplicates, setDuplicates] = useState<Media[][] | null>(null);
  const [mini, setMini] = useState(false); const previousSize = useRef<{ width: number; height: number; pinned: boolean } | null>(null);
  const [sleepMinutes, setSleepMinutes] = useState(0); const [history, setHistory] = useState<string[]>(() => JSON.parse(localStorage.getItem('freelisten.search-history') || '[]'));
  const searchGeneration = useRef(0); const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const notify = useCallback((message: string) => { setToast(message); if (toastTimer.current) clearTimeout(toastTimer.current); toastTimer.current = setTimeout(() => setToast(''), 4500); }, []);
  const player = usePlayer(notify, Boolean(bootstrap?.authenticated));
  const desktop = bootstrap?.mode === 'desktop';
  const nativeDesktop = isDesktop();
  const saved = useMemo(() => new Set(library.filter(m => m.favorite).map(m => m.id)), [library]);
  const applyTheme = useCallback((theme: string) => { document.documentElement.dataset.theme = theme; localStorage.setItem('freelisten.theme', theme); }, []);

  const loadPlaylistTracks = useCallback(async (playlistId: string) => {
    const request = ++playlistRequest.current;
    const data = await api<PlaylistTracksResponse>(`/playlists/${playlistId}/tracks`);
    if (request !== playlistRequest.current || currentPlaylist.current?.id !== playlistId) return;
    setSelectedPlaylist(data.playlist);
    setPlaylistTracks(playlistRows(data).filter(row => bootstrapMode.current === 'desktop' || online(row.media)));
  }, []);

  const refresh = useCallback(async () => {
    const { criteria, limit } = collectionRef.current;
    const request = ++mediaRequest.current;
    const pages = Math.ceil(limit / 500);
    const loadMedia = async () => {
      const chunks = await Promise.all(Array.from({ length: pages }, (_, index) => api<MediaPage>(`/media?${criteria}&limit=${Math.min(500, limit - index * 500)}&offset=${index * 500}`)));
      return { items: chunks.flatMap(chunk => chunk.items), total: chunks[0]?.total || 0 };
    };
    const [media, lists, statistics, status] = await Promise.all([
      loadMedia(), api<{ items: Playlist[] }>('/playlists'), api<Statistics>('/statistics'), api<SyncStatus>('/sync/status'),
    ]);
    if (collectionRef.current.criteria === criteria && collectionRef.current.limit === limit && request > lastAppliedRequest.current) {
      lastAppliedRequest.current = request;
      setListing({ ...media, query: criteria });
      if (criteria === collectionQuery('home', '', 'all', bootstrapMode.current === 'desktop')) setFavoriteTotal(media.total);
    }
    setPlaylists(lists.items); setStats(statistics); setSync(status);
    if (currentPage.current === 'playlist' && currentPlaylist.current) {
      await loadPlaylistTracks(currentPlaylist.current.id).catch(() => {});
    }
  }, []);
  useEffect(() => { if (!bootstrap?.authenticated) return; const timer = setTimeout(() => { void refresh().catch(() => {}); }, 200); return () => clearTimeout(timer); }, [criteria, bootstrap?.authenticated, refresh]);
  useEffect(() => {
    applyTheme(localStorage.getItem('freelisten.theme') || 'system');
    void initializeApi().then(() => api<Bootstrap>('/bootstrap')).then(setBootstrap).catch(e => setError(String(e)));
    const expired = () => { setBootstrap(old => old ? { ...old, authenticated: false } : old); };
    window.addEventListener('auth-expired', expired); return () => window.removeEventListener('auth-expired', expired);
  }, [applyTheme]);
  useEffect(() => {
    if (!bootstrap?.authenticated) return;
    void refresh().catch(e => setError(String(e)));
    const timer = setInterval(() => { void refresh().catch(() => {}); }, 3000);
    return () => clearInterval(timer);
  }, [bootstrap?.authenticated, refresh, applyTheme]);
  useEffect(() => {
    if (!desktop || !bootstrap?.authenticated) return;
    const controller = new AbortController(); let lastSync = 0;
    void subscribeEvents<{ jobs: Job[]; sync: SyncStatus }>(event => {
      setJobs(event.jobs); setSync(previous => ({ ...(previous || { pending: 0, configuration: {} }), ...event.sync }));
      if (event.sync.last_success && event.sync.last_success !== lastSync) { lastSync = event.sync.last_success; void refresh().catch(() => {}); }
    }, controller.signal);
    return () => controller.abort();
  }, [desktop, bootstrap?.authenticated, refresh]);
  useEffect(() => { if (bootstrap?.authenticated && player.ready) void api<Preferences>('/preferences').then(p => { applyTheme(p.theme); void player.volume(p.volume); }).catch(() => {}); }, [bootstrap?.authenticated, player.ready, applyTheme]);
  useEffect(() => {
    if (!desktop || !bootstrap?.authenticated) return;
    const update = () => { void api<{ items: Job[] }>('/jobs').then(data => setJobs(data.items)).catch(() => {}); };
    update(); const timer = setInterval(update, 1500); return () => clearInterval(timer);
  }, [desktop, bootstrap?.authenticated]);
  useEffect(() => {
    if (!nativeDesktop || !bootstrap?.authenticated) return;
    let disposed = false; let stop: (() => void) | undefined;
    void import('@tauri-apps/api/webview').then(({ getCurrentWebview }) => getCurrentWebview().onDragDropEvent(event => { if (event.payload.type === 'drop') void send('/jobs', { kind: 'scan', paths: event.payload.paths }).then(() => { setPage('jobs'); notify('已加入媒体导入任务'); }).catch(e => notify(e.message)); })).then(unlisten => { if (disposed) unlisten(); else stop = unlisten; });
    return () => { disposed = true; stop?.(); };
  }, [nativeDesktop, bootstrap?.authenticated, notify]);
  useEffect(() => {
    if (!sleepMinutes) return;
    const timer = setTimeout(() => { void player.pause(); setSleepMinutes(0); notify('睡眠定时已结束，播放已暂停'); }, sleepMinutes * 60000);
    return () => clearTimeout(timer);
  }, [sleepMinutes]);
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (target.closest('input,textarea,select,dialog')) return;
      if (e.code === 'Space' || (e.ctrlKey && e.key.toLowerCase() === 'p')) { e.preventDefault(); void player.toggle(); }
      else if (e.ctrlKey && e.key === 'ArrowRight') player.next();
      else if (e.ctrlKey && e.key === 'ArrowLeft') player.previous();
    };
    window.addEventListener('keydown', handler); return () => window.removeEventListener('keydown', handler);
  }, [player.toggle, player.next, player.previous]);
  useEffect(() => {
    if (!isDesktop()) return;
    let stopped = false; let unlisten: (() => void) | undefined;
    void import('@tauri-apps/api/event').then(({ listen }) => listen<string>('media-action', event => { if (event.payload === 'next') player.next(); else if (event.payload === 'previous') player.previous(); else if (event.payload === 'play') void player.resume(); else if (event.payload === 'pause') void player.pause(); else void player.toggle(); })).then(fn => { if (stopped) fn(); else unlisten = fn; });
    return () => { stopped = true; unlisten?.(); };
  }, [player.toggle, player.next, player.previous]);

  const task = async <T,>(action: () => Promise<T>): Promise<T | undefined> => { try { return await action(); } catch (e) { notify(e instanceof Error ? e.message : String(e)); } };
  async function search(value = query, number = 1, sort = order) {
    if (!value.trim()) return;
    const generation = ++searchGeneration.current;
    setPage('search'); setQuery(value); setSearchPage(number); setLoading(true); setError('');
    const nextHistory = [value, ...history.filter(v => v !== value)].slice(0, 20); setHistory(nextHistory); localStorage.setItem('freelisten.search-history', JSON.stringify(nextHistory));
    try {
      const direct = /^https:\/\/|^BV[A-Za-z0-9]{10}$|^av\d+$/i.test(value.trim());
      const data = await api<{ items: Media[]; total: number }>(direct ? '/inspect?url=' + encodeURIComponent(value.trim()) : `/search?q=${encodeURIComponent(value)}&page=${number}&order=${sort}`);
      if (generation === searchGeneration.current) { setResults(data.items); setResultTotal(data.total); }
    } catch (e) { if (generation === searchGeneration.current) setError(e instanceof Error ? e.message : String(e)); }
    finally { if (generation === searchGeneration.current) setLoading(false); }
  }
  async function save(media: Media) {
    await task(async () => {
      const favorite = !(media.favorite || saved.has(media.id));
      const updated = await send<Media>('/media', { ...mediaInput(media), favorite });
      setResults(items => items.map(item => item.id === updated.id ? updated : item));
      await refresh(); notify(favorite ? '已收藏到我的媒体' : '已取消收藏，歌单和本地文件会保留');
    });
  }
  async function openPlaylist(playlist: Playlist) {
    currentPlaylist.current = playlist;
    setSelectedPlaylist(playlist); setPage('playlist'); setLoading(true);
    try {
      await loadPlaylistTracks(playlist.id);
    } catch (e) { notify(String(e)); } finally { setLoading(false); }
  }
  async function importFiles() {
    if (isDesktop()) {
      const { open } = await import('@tauri-apps/plugin-dialog');
      const paths = await open({ multiple: true, title: '选择媒体文件' });
      if (paths) { await send('/jobs', { kind: 'scan', paths: Array.isArray(paths) ? paths : [paths] }); setPage('jobs'); }
    } else setModal({ type: 'import' });
  }
  async function moreMedia() {
    collectionRef.current.limit = Math.min(total, library.length + 100);
    await refresh();
  }
  const playFullCollection = () => player.playCollection(async () => {
    const data = await api<{ items: Media[] }>(`/media/queue?${criteria}`);
    return data.items;
  });
  const current = player.queue.current;
  const visiblePlaylistTracks = playlistTracks.filter(({ media }) =>
    (filter === 'all' || media.kind === filter || (filter === 'audio' && online(media))) &&
    `${media.title} ${media.artist} ${media.uploader}`.toLowerCase().includes(localQuery.toLowerCase())
  );
  const visibleEntryIds = visiblePlaylistTracks.map(row => row.entryId);
  const collection = page === 'playlist' ? visiblePlaylistTracks.map(row => row.media) : library;
  async function reorderPlaylist(from: string, to: string) {
    if (!selectedPlaylist) return;
    const sourceIndex = visibleEntryIds.indexOf(from);
    const targetIndex = visibleEntryIds.indexOf(to);
    if (sourceIndex < 0 || targetIndex < 0 || sourceIndex === targetIndex) return;
    const order = reorderVisible(selectedPlaylist.entry_ids, visibleEntryIds, sourceIndex, targetIndex);
    const updated = await send<Playlist>(`/playlists/${selectedPlaylist.id}`, { ...playlistInput(selectedPlaylist), ...playlistOrder(selectedPlaylist, order) }, 'PUT');
    setSelectedPlaylist(updated); await openPlaylist(updated); await refresh();
  }
  async function toggleMini() {
    const { getCurrentWindow } = await import('@tauri-apps/api/window');
    const { LogicalSize, PhysicalSize } = await import('@tauri-apps/api/dpi');
    const window = getCurrentWindow();
    if (!mini) { const size = await window.innerSize(); previousSize.current = { width: size.width, height: size.height, pinned: await window.isAlwaysOnTop() }; await window.setMinSize(new LogicalSize(360, 100)); await window.setSize(new LogicalSize(440, 110)); await window.setAlwaysOnTop(true); }
    else { await window.setMinSize(new LogicalSize(880, 600)); const size = previousSize.current; if (size) { await window.setSize(new PhysicalSize(size.width, size.height)); await window.setAlwaysOnTop(size.pinned); } }
    document.documentElement.dataset.mini = mini ? '' : 'true'; setMini(!mini);
  }
  const listProps = (items: Media[], grid = false) => ({ items, grid, saved, desktop: Boolean(desktop), play: (index: number, video = false) => { player.play(items, index, video ? 'video' : 'audio'); if (video) setPage('playing'); }, save, enqueue: player.enqueue, menu: (media: Media, entryId?: string) => setModal({ type: 'media', media, entryId }), download: (media: Media) => setModal({ type: 'download', media }) });

  if (!bootstrap) return <div className="boot-screen"><Headphones size={40} /><h1>自由听</h1>{error ? <p role="alert">{error}</p> : <LoaderCircle className="spin" />}</div>;
  if (!bootstrap.authenticated) return <Login onLogin={async password => { await send('/auth/login', { password }); setBootstrap(await api<Bootstrap>('/bootstrap')); }} />;

  return <div className="app-shell">
    <aside className="sidebar"><button className="brand" onClick={() => setPage('home')}><span className="brand-symbol"><Headphones size={24} /></span><span>自由听<small>FREELISTEN</small></span></button>
      <div className="nav-caption">你的音乐空间</div><nav>{[
        ['home', Home, '为你'], ['search', Search, '发现音乐'], ['favorites', Heart, '我的收藏'], ...(desktop ? [['library', Library, '本地媒体']] : []),
      ].map(([id, Icon, label]) => { const Component = Icon as typeof Home; return <button key={String(id)} className={page === id ? 'active' : ''} onClick={() => { setPage(id as Page); setFilter('all'); }}><Component size={19} /><span>{String(label)}</span>{id === 'favorites' && <small>{favoriteTotal || ''}</small>}</button>; })}</nav>
      <div className="nav-caption playlist-caption">我的歌单<button title="新建歌单" onClick={() => setModal({ type: 'playlist' })}><Plus size={17} /></button></div>
      <div className="playlist-nav">{playlists.length ? playlists.map(playlist => <button key={playlist.id} className={page === 'playlist' && selectedPlaylist?.id === playlist.id ? 'active' : ''} onClick={() => void task(() => openPlaylist(playlist))}><ListMusic size={18} /><span>{playlist.name}</span></button>) : <button className="create-playlist" onClick={() => setModal({ type: 'playlist' })}><Plus size={18} /> 创建第一份歌单</button>}</div>
      <div className="sidebar-bottom"><nav>{desktop && <button className={page === 'jobs' ? 'active' : ''} onClick={() => setPage('jobs')}><ArrowDownToLine size={18} />任务中心{jobs.some(j => j.state === 'running') && <span className="dot" />}</button>}<button className={page === 'statistics' ? 'active' : ''} onClick={() => setPage('statistics')}><BarChart3 size={18} />听歌足迹</button><button className={page === 'settings' ? 'active' : ''} onClick={() => setPage('settings')}><Settings2 size={18} />设置</button></nav><div className="profile"><span className="avatar">听</span><div><strong>我的私人音乐空间</strong><small><Cloud size={11} /> {desktop ? sync?.state === 'idle' ? '资料已同步' : sync?.state === 'offline' ? '离线修改已保留' : '本地优先，随时可听' : '私有云 · 只属于你'}</small></div><span className="status-dot" /></div></div>
    </aside>
    <div className="workspace"><header className="topbar"><div className="topbar-heading"><span className="mini-brand"><Headphones size={22} /></span><span>{page === 'playing' ? '正在播放' : '听你喜欢的，自由一点。'}</span></div><form className="search-field" onSubmit={e => { e.preventDefault(); void search(); }}><Search size={18} /><input aria-label="搜索音乐或 B 站链接" placeholder="搜索音乐，或粘贴 BV 号 / B 站链接" value={query} onChange={e => setQuery(e.target.value)} /><kbd>↵</kbd></form><button title="播放队列" className="header-queue" onClick={() => setQueueOpen(!queueOpen)}><ListMusic size={20} /></button></header>
      <main className="content" key={page}>
        {page === 'home' && <><section className="welcome"><div><span className="eyebrow"><span className="tiny-dot" /> YOUR SOUND, YOUR SPACE</span><h1>好音乐，<br />值得随时再听。</h1><p>从一次偶然发现，到每一天的陪伴。<br />把喜欢的声音，放进属于自己的音乐空间。</p><div className="hero-actions"><button className="primary" onClick={() => { if (library.length) void task(playFullCollection); else { setPage('search'); document.querySelector<HTMLInputElement>('.search-field input')?.focus(); } }}><Play size={17} fill="currentColor" />{library.length ? '播放我的收藏' : '发现第一首音乐'}</button>{desktop && <button className="text-button" onClick={() => void task(importFiles)}>导入本地音乐 <ArrowRight size={17} /></button>}</div></div><div className="hero-art" aria-hidden="true"><div className="record-sleeve"><span>THE SOUNDS<br />WE KEEP.</span><AudioLines size={80} strokeWidth={1} /><small>VOL. 02 — FREELISTEN</small></div><div className="vinyl"><div><Music2 size={24} /></div></div><span className="floating-note">♪</span></div></section>
          <section className="overview"><div><Heart size={21} /><strong>{total}</strong><span>收藏的作品</span></div><div><ListMusic size={21} /><strong>{playlists.length}</strong><span>专属歌单</span></div><div><Headphones size={21} /><strong>{Math.round((stats?.total_seconds || 0) / 60)}<small> 分钟</small></strong><span>与音乐相伴</span></div></section>
          <div className="section-title"><div><span className="eyebrow">YOUR COLLECTION</span><h2>最近加入</h2></div><button className="text-button" onClick={() => setPage('favorites')}>查看全部 <ArrowRight size={17} /></button></div>{library.length ? <MediaList {...listProps(library.filter(m => desktop || online(m)).slice(0, 8), true)} /> : <div className="collection-empty"><div><Disc3 size={32} /></div><h3>留个位置，给下一首心动</h3><p>搜索并收藏喜欢的作品，或从本地文件开始。</p><button onClick={() => setPage('search')}>开始探索 <ArrowRight size={16} /></button></div>}
        </>}
        {page === 'search' && <><div className="page-title"><div><span className="eyebrow">DISCOVER SOMETHING GOOD</span><h1>{query ? `探索「${query.length > 25 ? query.slice(0, 25) + '…' : query}」` : '发现下一首喜欢'}</h1><p>{resultTotal ? `${resultTotal.toLocaleString()} 个结果 · 来自 B 站` : '音乐、现场、翻唱、原声，一起听听看。'}</p></div><select aria-label="搜索排序" value={order} onChange={e => { setOrder(e.target.value); if (query) void search(query, 1, e.target.value); }}><option value="totalrank">综合排序</option><option value="click">播放最多</option><option value="pubdate">最新发布</option></select></div>
          {!query && <><div className="discovery-tags">{['独立音乐', '游戏原声', 'Live 现场', '纯音乐', '翻唱', '爵士'].map(tag => <button key={tag} onClick={() => void search(tag)}>{tag} <ArrowRight size={15} /></button>)}</div>{history.length > 0 && <section className="history-section"><div className="section-title"><h2>最近搜索</h2><button onClick={() => { setHistory([]); localStorage.removeItem('freelisten.search-history'); }}>清除</button></div><div className="history-tags">{history.map(item => <button key={item} onClick={() => void search(item)}>{item}</button>)}</div></section>}</>}
          {loading ? <Loading text="正在寻找好声音…" /> : error ? <div className="error-state" role="alert"><h3>暂时没能完成搜索</h3><p>{error}</p><button onClick={() => void search()}>重试</button></div> : results.length ? <><MediaList {...listProps(results, true)} /><div className="pagination"><button disabled={searchPage <= 1} onClick={() => void search(query, searchPage - 1)}><ChevronLeft size={16} />上一页</button><span>第 {searchPage} 页</span><button disabled={searchPage * 20 >= resultTotal} onClick={() => void search(query, searchPage + 1)}>下一页<ChevronRight size={16} /></button></div></> : query ? <Empty title="没有找到相关作品" description="换个关键词，或直接粘贴 B 站视频链接。" /> : null}
        </>}
        {['library', 'favorites', 'playlist'].includes(page) && <><div className="page-title"><div><span className="eyebrow">{page === 'playlist' ? 'MADE BY YOU' : 'A LIBRARY OF YOUR OWN'}</span><h1>{page === 'playlist' ? selectedPlaylist?.name : page === 'library' ? '本地媒体' : '我的收藏'}</h1><p>{page === 'playlist' ? `${playlistTracks.length} 个可播放作品` : `${total} 个作品 · 每一份喜欢，都值得留住`}</p></div><div className="inline-actions">{desktop && <button onClick={() => void task(importFiles)}><FolderOpen size={17} /> 导入媒体</button>}{collection.length > 0 && <button className="primary" onClick={() => { if (page === 'playlist') player.play(collection); else void task(playFullCollection); }}><Play size={16} fill="currentColor" /> 播放全部</button>}</div></div><div className="library-toolbar"><div className="inline-actions"><button className={bulkMode ? 'liked' : ''} onClick={() => { setBulkMode(!bulkMode); setSelectedIds(new Set()); }}>批量选择</button>{selectedIds.size > 0 && <button onClick={() => setBatchOpen(true)}>编辑 {selectedIds.size} 项</button>}<button title="检查重复候选" onClick={() => void task(async () => { const result = await api<{ groups: Media[][] }>('/library/duplicates'); setDuplicates(result.groups); })}><SlidersHorizontal size={16} /></button></div><div className="tabs">{([['all', '全部'], ['audio', '音乐'], ['video', '视频']] as const).filter(([value]) => desktop || value !== 'video').map(([value, label]) => <button key={value} className={filter === value ? 'active' : ''} onClick={() => setFilter(value)}>{label}</button>)}</div><div className="inline-actions"><div className="inline-search"><Search size={15} /><input aria-label="筛选收藏" placeholder="筛选标题或艺术家" value={localQuery} onChange={e => setLocalQuery(e.target.value)} /></div>{page === 'playlist' && selectedPlaylist && <button title="导出歌单" onClick={() => void task(async () => { saveFile(selectedPlaylist.name + '.json', JSON.stringify(await api(`/playlists/${selectedPlaylist.id}/export`), null, 2)); })}><ArrowDownToLine size={18} /></button>}</div></div>
          {loading ? <Loading /> : collection.length ? <MediaList {...listProps(collection)} entryIds={page === 'playlist' ? visibleEntryIds : undefined} selected={bulkMode ? selectedIds : undefined} toggleSelect={id => setSelectedIds(previous => { const next = new Set(previous); if (next.has(id)) next.delete(id); else next.add(id); return next; })} reorder={page === 'playlist' ? (from, to) => { void task(() => reorderPlaylist(from, to)); } : undefined} /> : <Empty title={page === 'playlist' ? '这份歌单，等你来填满' : '还没有收藏作品'} description="找到喜欢的作品后，点击更多操作加入歌单。" />}{page !== 'playlist' && library.length < total && <div className="pagination"><button onClick={() => void task(moreMedia)}>加载更多</button></div>}{page === 'playlist' && selectedPlaylist && <div className="playlist-controls"><button onClick={() => { const name = window.prompt('新的歌单名称', selectedPlaylist.name); if (name?.trim()) void task(async () => { const updated = await send<Playlist>(`/playlists/${selectedPlaylist.id}`, { ...playlistInput(selectedPlaylist), name }, 'PUT'); setSelectedPlaylist(updated); await openPlaylist(updated); await refresh(); }); }}>重命名</button><button className="danger" onClick={() => { if (window.confirm('移除这份歌单？收藏的作品会保留。')) void task(async () => { await api(`/playlists/${selectedPlaylist.id}`, { method: 'DELETE' }); setPage('favorites'); await refresh(); }); }}>删除歌单</button></div>}</>}
        {page === 'playing' && <NowPlaying media={current?.media} mode={current?.mode} snapshot={player.snapshot} descriptor={player.descriptor} quality={player.quality} onQuality={value => { player.setQuality(value); notify('播放质量已选择，点击重新加载应用'); }} seek={player.seek} track={player.track} reload={player.reload} occluded={Boolean(modal) || queueOpen || batchOpen || mobilePlaylists} />}
        {page === 'jobs' && <><div className="page-title"><div><span className="eyebrow">WORKING IN THE BACKGROUND</span><h1>任务中心</h1><p>下载、转换与整理，进度尽在这里。</p></div><button className="primary" onClick={() => setModal({ type: 'convert' })}><Plus size={16} /> 本地转换</button></div>{jobs.length ? <div className="job-list">{jobs.map(job => <div className="job-card" key={job.id}><span className="job-symbol"><ArrowDownToLine size={22} /></span><div className="job-content"><h3>{job.payload.kind === 'scan' ? '导入媒体文件' : job.payload.kind === 'convert' ? '格式转换' : '下载媒体'}</h3><p>{job.payload.url || job.payload.input_path || '后台扫描与整理'}</p><progress max="1" value={job.progress} /><span className={job.state === 'failed' ? 'error-text' : 'muted'}>{job.error || job.phase}</span></div><div className="inline-actions">{['queued', 'running'].includes(job.state) ? <>{job.payload.kind === 'download' && <button onClick={() => void task(() => send(`/jobs/${job.id}/pause`, {}))}>暂停</button>}<button onClick={() => void task(() => send(`/jobs/${job.id}/cancel`, {}))}>取消</button></> : job.state !== 'completed' && <button onClick={() => void task(() => send(`/jobs/${job.id}/${job.state === 'paused' ? 'resume' : 'retry'}`, {}))}>恢复 / 重试</button>}</div></div>)}</div> : <Empty title="让任务在后台慢慢完成" description="从作品卡片下载，或创建一个本地格式转换任务。" />}</>}
        {page === 'statistics' && <><div className="page-title"><div><span className="eyebrow">LIFE, WITH A SOUNDTRACK</span><h1>听歌足迹</h1><p>那些反复播放的瞬间，组成了你的日常。</p></div></div><section className="overview"><div><Headphones size={21} /><strong>{Math.round((stats?.total_seconds || 0) / 60)}</strong><span>累计分钟</span></div><div><Play size={21} /><strong>{stats?.total_plays || 0}</strong><span>有效播放</span></div><div><Disc3 size={21} /><strong>{stats?.unique_media || 0}</strong><span>陪伴过的作品</span></div></section><div className="section-title"><h2>常听的声音</h2></div>{stats?.top.length ? <div className="stats-ranking">{stats.top.map((item, index) => <div key={item.id}><span>{String(index + 1).padStart(2, '0')}</span><strong>{item.title}</strong><div className="stat-bar"><i style={{ width: `${item.seconds / stats.top[0].seconds * 100}%` }} /></div><small>{Math.round(item.seconds / 60)} 分钟</small></div>)}</div> : <Empty title="每一段陪伴，都会被记住" description="播放超过三秒后，这里会留下你的听歌足迹。" />}</>}
        {page === 'settings' && <SettingsView bootstrap={bootstrap} notify={notify} applyTheme={applyTheme} />}
      </main>
    </div>
    <nav className="mobile-nav" aria-label="移动端导航"><button onClick={() => setPage('home')}><Home size={19} /><span>为你</span></button><button onClick={() => setPage('search')}><Search size={19} /><span>发现</span></button><button onClick={() => setPage('favorites')}><Heart size={19} /><span>收藏</span></button><button onClick={() => setMobilePlaylists(true)}><ListMusic size={19} /><span>歌单</span></button><button onClick={() => setPage('settings')}><Settings2 size={19} /><span>设置</span></button></nav><footer className="player-bar"><button className="player-info" onClick={() => setPage('playing')}><Cover media={current?.media} /><div><strong>{current?.media.title || '今天，想听点什么？'}</strong><small>{current ? current.media.artist || current.media.uploader : '从一首喜欢的音乐开始'}</small></div></button><div className="player-center"><div className="transport"><button title={`播放模式：${({ loop: '列表循环', single: '单曲循环', sequential: '顺序播放', shuffle: '随机播放' })[player.queue.mode]}`} onClick={() => { const modes: PlayMode[] = ['loop', 'single', 'sequential', 'shuffle']; player.mode(modes[(modes.indexOf(player.queue.mode) + 1) % modes.length]); }}>{player.queue.mode === 'shuffle' ? <Shuffle size={17} /> : <Repeat2 size={17} />}<small>{player.queue.mode === 'single' ? '1' : player.queue.mode === 'sequential' ? '→' : ''}</small></button><button title="上一首" onClick={player.previous}><SkipBack size={20} fill="currentColor" /></button><button className="main-play" aria-label={['playing', 'loading', 'buffering'].includes(player.snapshot.state) ? '暂停' : '播放'} onClick={() => void task(player.toggle)}>{['loading', 'buffering'].includes(player.snapshot.state) ? <LoaderCircle className="spin" size={22} /> : player.snapshot.state === 'playing' ? <Pause fill="currentColor" size={20} /> : <Play fill="currentColor" size={20} />}</button><button title="下一首" onClick={() => player.next()}><SkipForward size={20} fill="currentColor" /></button><button title="睡眠定时" onClick={() => { setSleepMinutes(sleepMinutes ? 0 : 30); notify(sleepMinutes ? '已关闭睡眠定时' : '将在 30 分钟后暂停'); }} className={sleepMinutes ? 'liked' : ''}><Moon size={17} /></button></div><div className="progress-row"><span>{formatTime(player.snapshot.position_ms)}</span><input aria-label="播放进度" type="range" min="0" max={Math.max(player.snapshot.duration_ms || current?.media.duration_ms || 0, 1)} value={Math.min(player.snapshot.position_ms, player.snapshot.duration_ms || current?.media.duration_ms || 1)} onChange={e => void player.seek(Number(e.target.value))} /><span>{formatTime(player.snapshot.duration_ms || current?.media.duration_ms || 0)}</span></div></div><div className="player-options"><select aria-label="倍速" value={player.snapshot.rate} onChange={e => void player.rate(Number(e.target.value))}>{[0.5, 0.75, 1, 1.25, 1.5, 2].map(rate => <option key={rate} value={rate}>{rate}×</option>)}</select><Volume2 size={18} /><input aria-label="音量" type="range" min="0" max="100" value={player.snapshot.volume} onChange={e => void player.volume(Number(e.target.value))} /><button aria-label="打开播放队列" className={queueOpen ? 'liked' : ''} onClick={() => setQueueOpen(!queueOpen)}><ListMusic size={21} /><small>{player.queue.items.length || ''}</small></button></div></footer>
    {queueOpen && <aside className="queue-panel" aria-label="播放队列"><div className="queue-heading"><div><h2>接下来播放</h2><p>{player.queue.items.length} 个作品</p></div><button aria-label="关闭队列" onClick={() => setQueueOpen(false)}><X size={20} /></button></div>{player.queue.items.length ? player.queue.items.map((item, index) => <div key={item.id} className={'queue-row ' + (index === player.queue.index ? 'active' : '')} draggable onDragStart={e => e.dataTransfer.setData('text/plain', String(index))} onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); player.move(Number(e.dataTransfer.getData('text/plain')), index); }}><button className="queue-item" onClick={() => void player.select(index)}><Cover media={item.media} /><div><strong>{item.media.title}</strong><small>{item.media.artist || item.media.uploader}</small></div>{index === player.queue.index && <AudioLines size={18} />}</button><button aria-label={`移除 ${item.media.title}`} onClick={() => player.remove(item.id)}><X size={15} /></button></div>) : <Empty title="队列还空着" description="把喜欢的作品加入下一首播放。" />}</aside>}
    {nativeDesktop && <button className="mini-toggle" title={mini ? '恢复完整播放器' : '迷你播放器'} onClick={() => void task(toggleMini)}>{mini ? <ArrowRight size={15} /> : <Music2 size={15} />}</button>}
    {batchOpen && <Dialog title="批量编辑" close={() => setBatchOpen(false)}><BatchEditor ids={[...selectedIds]} done={() => { setBatchOpen(false); setSelectedIds(new Set()); void refresh(); }} notify={notify} /></Dialog>}
    {mobilePlaylists && <Dialog title="我的歌单" close={() => setMobilePlaylists(false)}><div className="dialog-body mobile-playlist-list">{playlists.map(playlist => <button key={playlist.id} onClick={() => { setMobilePlaylists(false); void task(() => openPlaylist(playlist)); }}><ListMusic size={18} />{playlist.name}</button>)}<button className="primary" onClick={() => { setMobilePlaylists(false); setModal({ type: 'playlist' }); }}><Plus size={17} />新建歌单</button></div></Dialog>}
    {duplicates && <Dialog title="重复候选" close={() => setDuplicates(null)}><div className="dialog-body"><p>根据标题与时长查找相近作品，版本差异请人工核对。</p>{duplicates.length ? duplicates.map((group, index) => <section key={index}>{group.map(media => <p key={media.id}>{media.title} · {media.artist || media.uploader} · {formatTime(media.duration_ms)}</p>)}<hr /></section>) : <p>没有找到明显的重复候选。</p>}</div></Dialog>}
    {toast && <div className="toast" role="status"><Check size={17} />{toast}</div>}
    {modal && <ActionDialog key={modal.type + (modal.entryId || modal.media?.id || '')} modal={modal} close={() => setModal(null)} playlists={playlists} sourcePlaylist={page === 'playlist' ? selectedPlaylist : null} desktop={Boolean(desktop)} notify={notify} onSuccess={refresh} onJob={() => setPage('jobs')} enqueue={player.enqueue} playVideo={media => { player.play([media], 0, 'video'); setPage('playing'); }} />}
  </div>;
}

function Loading({ text = '正在加载…' }: { text?: string }) { return <div className="loading-state"><LoaderCircle className="spin" /><p>{text}</p></div>; }
function Empty({ title, description }: { title: string; description: string }) { return <div className="empty-state"><Music2 size={38} strokeWidth={1.2} /><h3>{title}</h3><p>{description}</p></div>; }
function Login({ onLogin }: { onLogin: (password: string) => Promise<void> }) {
  const [password, setPassword] = useState(''); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  return <div className="login-scene"><div className="login-art"><Headphones size={45} /><h1>自由听</h1><p>你的声音，你的空间。</p><div className="login-vinyl"><Disc3 size={180} strokeWidth={0.5} /></div><small>FREELISTEN · YOUR SOUND, YOUR SPACE</small></div><form className="login-form" onSubmit={e => { e.preventDefault(); setBusy(true); void onLogin(password).catch(e => setError(e.message)).finally(() => setBusy(false)); }}><span className="eyebrow">WELCOME BACK</span><h2>回到你的音乐空间</h2><p>使用私有服务的管理员密码登录。</p><label>密码<input type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} placeholder="输入管理员密码" /></label>{error && <p role="alert" className="error-text">{error}</p>}<button className="primary" disabled={busy}>{busy ? '正在登录…' : '进入播放器'}<ArrowRight size={17} /></button></form></div>;
}

function ActionDialog({ modal, close, playlists, sourcePlaylist, desktop, notify, onSuccess, onJob, enqueue, playVideo }: { modal: NonNullable<Modal>; close: () => void; playlists: Playlist[]; sourcePlaylist: Playlist | null; desktop: boolean; notify: (message: string) => void; onSuccess: () => Promise<void>; onJob: () => void; enqueue: (media: Media) => void; playVideo: (media: Media) => void }) {
  const [name, setName] = useState(''); const [path, setPath] = useState(''); const [output, setOutput] = useState('');
  const [format, setFormat] = useState('original'); const [video, setVideo] = useState(false); const [busy, setBusy] = useState(false); const [error, setError] = useState(''); const [playlist, setPlaylist] = useState('');
  const [edited, setEdited] = useState(modal.media); const media = modal.media;
  const run = async (action: () => Promise<void>) => { setBusy(true); setError(''); try { await action(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); } };
  const titles = { playlist: '新建歌单', media: '作品信息', download: '保存到本地', convert: '本地格式转换', import: '导入本地媒体' };
  async function addToPlaylist() {
    const target = playlists.find(p => p.id === playlist);
    if (!target || !edited) return;
    await send('/media', mediaInput(edited));
    if (!target.items.includes(edited.id)) {
      await send(`/playlists/${target.id}`, {
        ...playlistInput(target),
        items: [...target.items, edited.id],
        entry_ids: [...target.entry_ids, crypto.randomUUID()],
      }, 'PUT');
    }
    await onSuccess();
    notify('已加入歌单');
  }
  async function removeFromPlaylist() {
    const entryId = modal.entryId;
    if (!sourcePlaylist || !entryId || !sourcePlaylist.entry_ids.includes(entryId))
      throw new Error('该条目已从歌单移除');
    const remaining = sourcePlaylist.entry_ids.filter(id => id !== entryId);
    await send(`/playlists/${sourcePlaylist.id}`, {
      ...playlistInput(sourcePlaylist), ...playlistOrder(sourcePlaylist, remaining),
    }, 'PUT');
    await onSuccess(); close(); notify('已从这份歌单移除');
  }
  return <Dialog title={titles[modal.type]} close={close} wide={modal.type === 'media'}><form className="dialog-body" onSubmit={e => { e.preventDefault(); void run(async () => {
    if (modal.type === 'playlist') { const id = crypto.randomUUID(); await send(`/playlists/${id}`, { id, name, items: [] }, 'PUT'); notify('歌单已创建'); }
    else if (modal.type === 'media' && edited) { await send('/media', Object.fromEntries(Object.entries(edited).filter(([key]) => fields.includes(key)))); notify('作品信息已保存'); }
    else if (modal.type === 'import') { await send('/jobs', { kind: 'scan', paths: [path] }); onJob(); }
    else if (modal.type === 'convert') { await send('/jobs', { kind: 'convert', input_path: path, output_dir: output, format: format === 'original' ? 'mp3' : format }); onJob(); }
    else if (media) { await send('/media', mediaInput(media)); const preferences = await api<Preferences>('/preferences'); await send('/jobs', { kind: 'download', media_id: media.id, url: media.sources.find(s => s.kind === 'bilibili')?.page_url || '', video, format, output_dir: output || preferences.download_dir }); onJob(); }
    await onSuccess(); close();
  }); }}>
    {modal.type === 'playlist' && <label>歌单名称<input autoFocus required value={name} onChange={e => setName(e.target.value)} placeholder="给这份喜欢起个名字" maxLength={200} /></label>}
    {modal.type === 'media' && edited && <><div className="editor-header"><Cover media={edited} /><p>{edited.uploader || edited.artist}<small>{formatTime(edited.duration_ms)} · {edited.kind === 'video' ? '视频' : '音频'}</small></p></div><div className="editor-grid">{([['title', '标题'], ['artist', '艺术家'], ['album', '专辑'], ['cover_url', '封面地址']] as const).map(([key, title]) => <label key={key}>{title}<input required={key === 'title'} value={edited[key]} onChange={e => setEdited({ ...edited, [key]: e.target.value })} /></label>)}</div><label>上传封面<input type="file" accept="image/png,image/jpeg" onChange={e => { const file = e.target.files?.[0]; if (!file) return; if (file.size > 2000000) { setError('封面请使用小于 2 MB 的 PNG 或 JPEG 图片'); return; } const reader = new FileReader(); reader.onload = () => setEdited({ ...edited, cover_url: String(reader.result) }); reader.readAsDataURL(file); }} /></label><label>LRC 歌词<textarea rows={5} value={edited.lyrics} placeholder="[00:12.00]第一句歌词" onChange={e => setEdited({ ...edited, lyrics: e.target.value })} /></label><label>歌词偏移（毫秒）<input type="number" value={edited.lyric_offset_ms} onChange={e => setEdited({ ...edited, lyric_offset_ms: Number(e.target.value) })} /></label><div className="inline-actions"><button type="button" onClick={() => { enqueue(edited); close(); }}>下一首播放</button>{desktop && <button type="button" onClick={() => { playVideo(edited); close(); }}><Video size={16} /> 播放视频</button>}{edited.sources.find(s => s.kind === 'bilibili') && <a className="file-button" target="_blank" rel="noreferrer" href={edited.sources.find(s => s.kind === 'bilibili')?.page_url}>原站查看</a>}</div><div className="playlist-add"><select aria-label="选择歌单" value={playlist} onChange={e => setPlaylist(e.target.value)}><option value="">添加到歌单…</option>{playlists.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select><button type="button" disabled={!playlist || busy} onClick={() => void run(addToPlaylist)}>加入</button></div>{sourcePlaylist && modal.entryId && <button type="button" disabled={busy} onClick={() => void run(removeFromPlaylist)}>从当前歌单移除</button>}{desktop && edited.sources.some(s => s.kind === 'local') && <ArchiveControls mediaId={edited.id} refresh={onSuccess} />}{desktop && <><label>重新定位文件<input value={path} onChange={e => setPath(e.target.value)} placeholder="文件移动后，填写新的完整路径" /></label><button type="button" disabled={!path || busy} onClick={() => void run(async () => { await send(`/media/${edited.id}/relocate`, { path }); await onSuccess(); notify('文件位置已更新'); })}>更新文件位置</button><button type="button" onClick={() => void run(async () => { await send(`/media/${edited.id}?write_files=true`, mediaInput(edited), 'PUT'); notify('标签已写入，原文件备份已保留'); })}>写入标题、艺术家与专辑标签</button></>}<button type="button" className={edited.favorite ? 'danger' : ''} onClick={() => void run(async () => { await send('/media', { ...mediaInput(edited), favorite: !edited.favorite }); await onSuccess(); close(); })}>{edited.favorite ? '取消收藏' : '收藏此作品'}</button></>}
    {['import', 'convert'].includes(modal.type) && <label>{modal.type === 'convert' ? '输入文件路径' : '媒体文件或目录'}<input required value={path} onChange={e => setPath(e.target.value)} placeholder="填写完整路径" /></label>}
    {['download', 'convert'].includes(modal.type) && <>{media && <p>{media.title}</p>}{modal.type === 'download' && <label>内容类型<select value={video ? 'video' : 'audio'} onChange={e => { setVideo(e.target.value === 'video'); setFormat('original'); }}><option value="audio">音频</option><option value="video">视频（含音轨）</option></select></label>}<label>输出格式<select value={format} onChange={e => setFormat(e.target.value)}>{modal.type === 'download' && <option value="original">保留来源格式</option>}{(modal.type === 'convert' ? ['mp3', 'm4a', 'flac', 'mp4', 'mkv'] : video ? ['mp4', 'mkv'] : ['mp3', 'm4a', 'flac']).map(f => <option key={f} value={f}>{f.toUpperCase()}</option>)}</select></label><label>输出目录<input value={output} onChange={e => setOutput(e.target.value)} placeholder="留空使用默认媒体目录" /></label></>}
    {error && <p className="error-text" role="alert">{error}</p>}<div className="dialog-footer"><button type="button" onClick={close}>取消</button><button className="primary" disabled={busy || (modal.type === 'playlist' && !name.trim())}>{busy ? '处理中…' : modal.type === 'media' ? '保存信息' : modal.type === 'playlist' ? '创建歌单' : '开始任务'}</button></div>
  </form></Dialog>;
}
