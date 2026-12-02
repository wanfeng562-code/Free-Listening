import { useEffect, useRef, useState } from 'react';
import { api, send } from '../api';

type Connection = { connected: boolean; configured?: boolean; message?: string };
type Attempt = { id: string; state: string; url?: string; message?: string };
type Archive = { state: string; bytes: number; sha256: string; cached: boolean;
  replicas: { provider: 'quark'; state: string; verified_at: string; error?: string }[] };
const message = (error: unknown) => error instanceof Error ? error.message : '操作失败';

function DriveAccount({ status, refresh }: { status: Connection; refresh: () => Promise<void> }) {
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [quarkCode, setQuarkCode] = useState('');
  const refreshRef = useRef(refresh);
  refreshRef.current = refresh;
  const pending = attempt?.state === 'pending' ? attempt.id : '';
  useEffect(() => {
    if (!pending) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await api<Attempt>(`/drives/quark/authorize/${encodeURIComponent(pending)}`);
        if (!active) return;
        setAttempt(prev => ({ ...prev, ...next }));
        if (next.state === 'pending') timer = setTimeout(poll, 2000);
        else await refreshRef.current();
      } catch (e) { if (active) { setError(message(e)); setAttempt(null); } }
    }
    timer = setTimeout(poll, 1500);
    return () => { active = false; clearTimeout(timer); };
  }, [pending]);
  async function run(action: () => Promise<void>) {
    setBusy(true); setError('');
    try { await action(); } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  return <section className="settings-section"><h2>夸克网盘</h2><p>{status.connected ? '已授权' : status.message || '等待授权'}</p>
    <button type="button" disabled={busy || Boolean(pending) || status.configured === false} onClick={() => void run(async () => {
      const next = await send<Attempt>(`/drives/quark/authorize`, {}); setAttempt(next);
      if (next.state !== 'pending') await refresh();
    })}>{pending ? '等待官方授权…' : status.connected ? '重新授权' : '开始官方授权'}</button>
    {status.configured && <details><summary>已有夸克页面生成的授权码</summary>
      <label>一次性授权码<input type="password" autoComplete="off" value={quarkCode} onChange={e => setQuarkCode(e.target.value)} /></label>
      <button type="button" disabled={!quarkCode.trim() || busy || Boolean(pending)} onClick={() => void run(async () => {
        const code = quarkCode.trim(); setQuarkCode('');
        const next = await send<Attempt>('/drives/quark/authorization-code', { code }); setAttempt(next);
        if (next.state !== 'pending') await refresh();
      })}>完成夸克授权</button></details>}
    {attempt?.message && <p role="status">{attempt.message}</p>}{error && <p className="error-text" role="alert">{error}</p>}
  </section>;
}

export function CloudDrives() {
  const [state, setState] = useState<Connection | null>(null);
  const [error, setError] = useState('');
  async function refresh() {
    const result = await api<{ providers: { quark: Connection } }>('/drives');
    setState(result.providers.quark); setError('');
  }
  useEffect(() => { refresh().catch(e => setError(message(e))); }, []);
  return <>{error && <p role="alert">{error} <button onClick={() => refresh().catch(e => setError(message(e)))}>重新读取网盘状态</button></p>}
    {state && <DriveAccount status={state} refresh={refresh} />}</>;
}

export function ArchiveControls({ mediaId, refresh }: { mediaId: string; refresh: () => Promise<void> }) {
  const endpoint = `/media/${mediaId}/archive`;
  const [archive, setArchive] = useState<Archive | null>(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    api<Archive>(endpoint).then(data => { if (active) setArchive(data); })
      .catch(e => { if (active) setError(message(e)); });
    return () => { active = false; };
  }, [endpoint]);
  async function act(action: 'archive' | 'release' | 'evict') {
    setBusy(action); setError('');
    try {
      const result = await send<Archive>(action === 'archive' ? endpoint : endpoint + '/' + action, { providers: ['quark'] });
      setArchive(result); await refresh();
    } catch (e) {
      setError(message(e)); await api<Archive>(endpoint).then(setArchive).catch(() => {});
    } finally { setBusy(''); }
  }
  return <fieldset className="archive-controls"><legend>网盘归档</legend>
    {archive?.replicas.some(r => r.state === 'verified') && <p>夸克网盘 · 回读已校验</p>}
    {archive?.replicas.filter(r => r.error).map(r => <p className="error-text" key={r.provider}>夸克网盘 · {r.error}</p>)}
    {archive?.sha256 && <p className="archive-hash">{archive.bytes.toLocaleString()} 字节 · SHA-256 <code>{archive.sha256}</code></p>}
    {archive?.state === 'released' ? <p>本地原文件已释放。可直接从原歌单播放。{archive.cached && ' 本机已有播放缓存。'}</p> :
      <p>上传后会从夸克完整下载一次。释放本地空间前，会再次核对夸克副本与本地原文件。</p>}
    <div className="inline-actions">{archive?.state !== 'released' && <>
      <button type="button" disabled={!archive || Boolean(busy)} onClick={() => void act('archive')}>{busy === 'archive' ? '正在上传并回读…' : '上传并校验'}</button>
      <button type="button" disabled={archive?.state !== 'verified' || Boolean(busy)} onClick={() => void act('release')}>{busy === 'release' ? '正在重新校验…' : '校验并释放本地原文件'}</button></>}
      {archive?.cached && <button type="button" disabled={Boolean(busy)} onClick={() => void act('evict')}>清除本机播放缓存</button>}
    </div>{error && <p className="error-text" role="alert">{error}</p>}
  </fieldset>;
}
